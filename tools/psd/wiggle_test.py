from pathlib import Path

import numpy as np
from PIL import Image

INSPECT = Path("F:/easy_live2d/psd_inspect")
WORK = Path("F:/easy_live2d/psd_work")

from occlusion_fill import OFFSETS, load_layer
from build_v4 import ORDER_TOP_TO_BOTTOM


def canvas_for(index, filled):
    if filled:
        image = Image.open(WORK / filled).convert("RGBA")
        if image.size == (1727, 2935):
            return image
        top, left = OFFSETS[index]
        canvas = Image.new("RGBA", (1727, 2935), (0, 0, 0, 0))
        canvas.paste(image, (left, top))
        return canvas
    matches = list(INSPECT.glob(f"{index:02d}_*.png"))
    image = Image.open(matches[0]).convert("RGBA")
    top, left = OFFSETS[index]
    canvas = Image.new("RGBA", (1727, 2935), (0, 0, 0, 0))
    canvas.paste(image, (left, top))
    return canvas


def render(transforms, out_name):
    composite = Image.new("RGBA", (1727, 2935), (0, 0, 0, 0))
    for index, name, filled in reversed(ORDER_TOP_TO_BOTTOM):
        canvas = canvas_for(index, filled)
        if index in transforms:
            dx, dy, angle = transforms[index][:3]
            if angle:
                pivot = transforms[index][3] if len(transforms[index]) > 3 else (864, 500)
                canvas = canvas.rotate(angle, resample=Image.BICUBIC, center=pivot)
            canvas = canvas.transform(
                canvas.size, Image.AFFINE, (1, 0, -dx, 0, 1, -dy), resample=Image.BICUBIC
            )
        composite = Image.alpha_composite(composite, canvas)
    thumb = composite.copy()
    thumb.thumbnail((600, 600))
    bg = Image.new("RGB", thumb.size, (215, 215, 215))
    bg.paste(thumb, (0, 0), thumb)
    bg.save(WORK / out_name, quality=88)
    print("saved", out_name)


if __name__ == "__main__":
    render({9: (-25, -10, -4, (740, 300)), 11: (0, 0, 8, (600, 230))}, "wiggle_fronthair.jpg")
    render({2: (-30, -20, -6, (400, 1000)), 14: (-30, -20, 0)}, "wiggle_arm_r.jpg")
    render({6: (0, 0, 6, (750, 2200))}, "wiggle_tail.jpg")
    render({16: (30, 0, 2, (740, 400)), 9: (15, 0, 2, (740, 300)), 8: (10, 0, 0)}, "wiggle_head.jpg")
