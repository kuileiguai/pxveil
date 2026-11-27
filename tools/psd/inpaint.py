import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt


def inpaint_rgba(path_in, path_out, regions=None, dilate=0):
    image = Image.open(path_in).convert("RGBA")
    array = np.asarray(image).astype(np.float64)
    alpha = array[..., 3]
    hole = alpha < 250
    if regions is not None:
        mask = np.zeros_like(hole)
        for left, top, right, bottom in regions:
            mask[top:bottom, left:right] = True
        hole = hole & mask
    if dilate > 0:
        from scipy.ndimage import binary_dilation

        hole = binary_dilation(hole, iterations=dilate)
        if regions is not None:
            grown = np.zeros_like(hole)
            for left, top, right, bottom in regions:
                grown[
                    max(top - dilate, 0) : bottom + dilate,
                    max(left - dilate, 0) : right + dilate,
                ] = True
            hole = hole & grown
    if not hole.any():
        print("no holes")
        return
    indices = distance_transform_edt(
        hole, return_distances=False, return_indices=True
    )
    nearest = array[indices[0], indices[1]].copy()
    nearest_alpha = alpha[indices[0], indices[1]]
    bad = nearest_alpha < 200
    if bad.any():
        solid = alpha >= 200
        idx2 = distance_transform_edt(
            ~solid, return_distances=False, return_indices=True
        )
        fallback = array[idx2[0], idx2[1]]
        nearest[bad] = fallback[bad]
    dist = distance_transform_edt(hole)
    filled = array.copy()
    filled[hole, :3] = nearest[hole, :3]
    filled[hole, 3] = 255
    from scipy.ndimage import gaussian_filter

    weight = np.clip(dist / 25.0, 0.05, 1.0)
    color = filled[..., :3].copy()
    for sigma in (60, 30, 12):
        blurred = gaussian_filter(color * weight[..., None], sigma=(sigma, sigma, 0))
        norm = gaussian_filter(weight, sigma=sigma)
        smooth = blurred / np.maximum(norm[..., None], 1e-6)
        blend = np.clip(dist / 40.0, 0, 1)[..., None]
        color = np.where(hole[..., None], smooth * blend + color * (1 - blend), color)
    filled[..., :3] = color
    out = Image.fromarray(np.clip(filled, 0, 255).astype(np.uint8), "RGBA")
    out.save(path_out)
    print("saved", path_out, "hole px", int(hole.sum()))


if __name__ == "__main__":
    regions = None
    if len(sys.argv) > 3:
        regions = [tuple(map(int, part.split(","))) for part in sys.argv[3:]]
    inpaint_rgba(sys.argv[1], sys.argv[2], regions)
