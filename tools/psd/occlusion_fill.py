import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import (
    binary_dilation,
    binary_erosion,
    distance_transform_edt,
    gaussian_filter,
)

INSPECT = Path("F:/easy_live2d/psd_inspect")
WORK = Path("F:/easy_live2d/psd_work")
CANVAS = (2935, 1727)
OFFSETS = {
    0: (830, 149),
    1: (830, 254),
    2: (960, 209),
    3: (946, 905),
    4: (2155, 786),
    5: (2112, 524),
    6: (2011, 691),
    7: (187, 423),
    8: (449, 557),
    9: (259, 453),
    10: (792, 705),
    11: (55, 450),
    12: (527, 275),
    13: (503, 1018),
    14: (1647, 225),
    15: (1652, 1169),
    16: (55, 29),
}


def load_layer(prefix):
    matches = list(INSPECT.glob(f"{prefix}_*.png"))
    assert len(matches) == 1, matches
    image = Image.open(matches[0]).convert("RGBA")
    array = np.asarray(image).astype(np.float64)
    index = int(prefix)
    top, left = OFFSETS[index]
    canvas = np.zeros((CANVAS[0], CANVAS[1], 4), dtype=np.float64)
    canvas[top : top + array.shape[0], left : left + array.shape[1]] = array
    return canvas


def fill_layer(index, upper_indices, out_name, dilate=3, feather=2, regions=None, above_thresh=0.9, palette=None, close_gap=0, hole_mode=None):
    target = load_layer(f"{index:02d}")
    base_path = WORK / out_name
    if base_path.exists():
        base = np.asarray(Image.open(base_path).convert("RGBA")).astype(np.float64)
        target = np.where(base[..., 3:4] > 0, base, target)
    height, width = target.shape[:2]
    above = np.zeros((height, width), dtype=np.float64)
    for other_index in upper_indices:
        other = load_layer(f"{other_index:02d}")
        above = np.maximum(above, other[..., 3] / 255.0)
    alpha = target[..., 3]
    hole = alpha < 250
    if upper_indices:
        hole = hole & (above > above_thresh)
    if close_gap and not upper_indices:
        from scipy.ndimage import binary_fill_holes, binary_closing

        solid = alpha >= 250
        solid = binary_closing(solid, iterations=close_gap)
        enclosed = binary_fill_holes(solid) & (alpha < 250)
        hole = enclosed
    if hole_mode == "region_all":
        hole = alpha < 255
    if hole_mode == "extend_up":
        hole = np.zeros_like(alpha, dtype=bool)
        solid_cols = alpha >= 250
        max_up = 60
        for column in range(width):
            rows = np.nonzero(solid_cols[:, column])[0]
            if len(rows) == 0:
                continue
            top_row = rows[0]
            hole[max(top_row - max_up, 0) : top_row, column] = True
        hole &= alpha < 250
    if regions is not None:
        region_mask = np.zeros((height, width), dtype=bool)
        for left, top, right, bottom in regions:
            region_mask[top:bottom, left:right] = True
        hole = hole & region_mask
    if dilate:
        hole = binary_dilation(hole, iterations=dilate)
        if regions is not None:
            hole = hole & region_mask
    if not hole.any():
        print(out_name, "no holes")
        return
    dist, (iy, ix) = distance_transform_edt(
        hole, return_distances=True, return_indices=True
    )
    nearest = target[iy, ix].copy()
    if palette is not None:
        low, high = palette
        solid = alpha >= 200
        solid_lum = target[..., :3].mean(axis=-1)
        solid = solid & (solid_lum >= low) & (solid_lum <= high)
        if regions is not None:
            candidate = solid & region_mask
            if candidate.sum() > 500:
                solid = candidate
        jy, jx = distance_transform_edt(
            ~solid, return_distances=False, return_indices=True
        )
        nearest = target[jy, jx].copy()
    near_alpha = alpha[iy, ix]
    near_color = nearest[..., :3]
    luminance = near_color.mean(axis=-1)
    bad = (near_alpha < 200) | (luminance < 100) | (luminance > 245)
    if palette is not None:
        low, high = palette
        bad = bad | (luminance < low) | (luminance > high)
    if bad.any():
        solid = alpha >= 200
        solid_lum = target[..., :3].mean(axis=-1)
        solid = solid & (solid_lum >= 100) & (solid_lum <= 245)
        if palette is not None:
            low, high = palette
            solid = solid & (solid_lum >= low) & (solid_lum <= high)
        if regions is not None:
            candidate = solid & region_mask
            if candidate.sum() > 500:
                solid = candidate
            if not solid.any():
                solid = alpha >= 200
        jy, jx = distance_transform_edt(
            ~solid, return_distances=False, return_indices=True
        )
        nearest[bad] = target[jy, jx][bad]
    filled = target.copy()
    filled[hole, :3] = nearest[hole, :3]
    color = filled[..., :3].copy()
    if palette is not None:
        low, high = palette
        src = (alpha >= 200)
        src_lum = target[..., :3].mean(axis=-1)
        src = src & (src_lum >= low) & (src_lum <= high)
        if regions is not None:
            candidate = src & region_mask
            if candidate.sum() > 500:
                src = candidate
        mean_color = target[src, :3].mean(axis=0)
        source_color = np.tile(mean_color, (alpha.shape[0], alpha.shape[1], 1))
        source_color[src] = target[src, :3]
        source_weight = np.full(alpha.shape, 0.02)
        source_weight[src] = 1.0
        blurred = gaussian_filter(
            source_color * source_weight[..., None], sigma=(50, 50, 0)
        )
        norm = gaussian_filter(source_weight, sigma=50)
        smooth = blurred / np.maximum(norm[..., None], 1e-6)
        color[hole] = smooth[hole]
    else:
        weight = np.clip(dist / 25.0, 0.05, 1.0)
        weight[~hole] = 1.0
        for sigma in (60, 30, 12):
            blurred = gaussian_filter(color * weight[..., None], sigma=(sigma, sigma, 0))
            norm = gaussian_filter(weight, sigma=sigma)
            smooth = blurred / np.maximum(norm[..., None], 1e-6)
            blend = np.clip(dist / 40.0, 0, 1)[..., None]
            color = np.where(hole[..., None], smooth * blend + color * (1 - blend), color)
    filled[..., :3] = color
    new_alpha = np.where(hole, 255.0, alpha)
    if feather:
        edge = hole & ~binary_erosion(hole, iterations=feather)
        smoothed = gaussian_filter(new_alpha, sigma=feather / 2)
        new_alpha = np.where(edge, smoothed, new_alpha)
    filled[..., 3] = new_alpha
    out = Image.fromarray(np.clip(filled, 0, 255).astype(np.uint8), "RGBA")
    WORK.mkdir(exist_ok=True)
    out.save(WORK / out_name)
    print(out_name, "filled px", int(hole.sum()))


JOBS = {
    "backhair_head": dict(
        index=16,
        uppers=[7, 8, 9, 10, 12, 13],
        out="16_backhair_filled.png",
        regions=[(380, 150, 1100, 830)],
        dilate=1,
        palette=(100, 200),
    ),
    "backhair_strands": dict(
        index=16,
        uppers=[0, 1, 2, 3],
        out="16_backhair_filled.png",
        regions=[(0, 830, 480, 1750), (950, 830, 1400, 1750), (480, 830, 950, 1300)],
        dilate=1,
        base="16_backhair_filled.png",
    ),
    "face": dict(
        index=8,
        uppers=[],
        out="08_face_filled.png",
        regions=[(560, 430, 930, 770)],
        dilate=1,
        palette=(200, 255),
        hole_mode="region_all",
    ),
    "fronthair": dict(
        index=9,
        uppers=[],
        out="09_fronthair_filled.png",
        regions=[(560, 400, 920, 780)],
        dilate=1,
        palette=(100, 200),
        hole_mode="region_all",
    ),
    "sleeve_r": dict(
        index=2,
        uppers=[0, 1],
        out="02_sleeve_r_filled.png",
        regions=[(200, 940, 620, 1250)],
        dilate=1,
    ),
    "sleeve_l": dict(
        index=3,
        uppers=[0, 1],
        out="03_sleeve_l_filled.png",
        regions=[(890, 930, 1300, 1250)],
        dilate=1,
    ),
    "neck": dict(
        index=10,
        uppers=[0, 1, 8, 9],
        out="10_neck_filled.png",
        regions=[(680, 760, 830, 900)],
        dilate=1,
    ),
    "leg_r": dict(
        index=5,
        uppers=[],
        out="05_leg_r_filled.png",
        regions=[(500, 2000, 740, 2350)],
        dilate=1,
        hole_mode="extend_up",
    ),
    "leg_l": dict(
        index=4,
        uppers=[],
        out="04_leg_l_filled.png",
        regions=[(760, 2050, 1010, 2400)],
        dilate=1,
        hole_mode="extend_up",
    ),
    "headband": dict(
        index=7,
        uppers=[],
        out="07_headband_filled.png",
        regions=[(400, 180, 1080, 470)],
        dilate=1,
        close_gap=120,
        palette=(150, 235),
    ),
    "ahoge": dict(
        index=11,
        uppers=[7],
        out="11_ahoge_filled.png",
        regions=[(430, 40, 780, 250)],
        dilate=1,
    ),
}


if __name__ == "__main__":
    names = sys.argv[1:] or list(JOBS)
    for name in names:
        job = JOBS[name]
        fill_layer(
            job["index"],
            job["uppers"],
            job["out"],
            dilate=job.get("dilate", 3),
            regions=job.get("regions"),
            palette=job.get("palette"),
            close_gap=job.get("close_gap", 0),
            hole_mode=job.get("hole_mode"),
        )
