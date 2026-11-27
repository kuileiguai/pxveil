from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt, gaussian_filter

INSPECT = Path("F:/easy_live2d/psd_inspect")
WORK = Path("F:/easy_live2d/psd_work")


def main():
    path = list(INSPECT.glob("06_*.png"))[0]
    array = np.asarray(Image.open(path).convert("RGBA")).astype(np.float64)
    red, green, blue, alpha = (array[..., index] for index in range(4))
    lum = array[..., :3].mean(axis=-1)
    saturation = blue - red
    not_blue = (alpha > 0) & (saturation < 55) & (lum > 60)
    not_blue[:, 290:] = False
    from scipy.ndimage import binary_dilation, label

    not_blue = binary_dilation(not_blue, iterations=5)
    not_blue[:, 290:] = False
    not_blue |= (alpha > 0) & (np.arange(array.shape[1])[None, :] >= 175) & (np.arange(array.shape[1])[None, :] < 290) & (np.arange(array.shape[0])[:, None] >= 150)
    not_blue &= alpha > 0
    labels, count = label(not_blue)
    sizes = np.bincount(labels.ravel())
    keep = np.zeros(count + 1, bool)
    for lab in range(1, count + 1):
        ys0, xs0 = np.nonzero(labels == lab)
        if sizes[lab] > 200 and 100 < xs0.mean() < 285:
            keep[lab] = True
    not_blue = keep[labels]
    ys, xs = np.nonzero(not_blue)
    print("non-blue px", len(ys), "bbox", xs.min(), ys.min(), xs.max(), ys.max())
    array[not_blue, 3] = 0
    hole = not_blue
    dist, (iy, ix) = distance_transform_edt(
        hole, return_distances=True, return_indices=True
    )
    array[hole, :3] = array[iy, ix][hole, :3]
    array[hole, 3] = 255
    solid = (alpha > 0) & ~hole
    solid_lum = array[..., :3].mean(axis=-1)
    solid_sat = array[..., 2] - array[..., 0]
    solid = solid & (solid_sat >= 55) & (solid_lum <= 170)
    solid[:, 290:] = alpha[:, 290:] > 0
    jy, jx = distance_transform_edt(
        ~solid, return_distances=False, return_indices=True
    )
    array[hole, :3] = array[jy, jx][hole, :3]
    mean_color = array[solid, :3].mean(axis=0)
    source_color = np.tile(mean_color, (array.shape[0], array.shape[1], 1))
    source_color[solid] = array[solid, :3]
    source_weight = np.full(alpha.shape, 0.02)
    source_weight[solid] = 1.0
    blurred = gaussian_filter(
        source_color * source_weight[..., None], sigma=(40, 40, 0)
    )
    norm = gaussian_filter(source_weight, sigma=40)
    smooth = blurred / np.maximum(norm[..., None], 1e-6)
    array[hole, :3] = smooth[hole]
    out = Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), "RGBA")
    out.save(WORK / "06_tail_cleaned.png")
    bg = Image.new("RGB", out.size, (120, 200, 120))
    bg.paste(out, (0, 0), out)
    bg.thumbnail((800, 800))
    bg.save(WORK / "tail_cleaned_zoom.jpg", quality=90)
    print("saved")


if __name__ == "__main__":
    main()
