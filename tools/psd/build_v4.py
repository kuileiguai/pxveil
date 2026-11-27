from pathlib import Path

import numpy as np
import pytoshop
from PIL import Image
from pytoshop import layers as ps_layers
from pytoshop.enums import ColorMode

INSPECT = Path("F:/easy_live2d/psd_inspect")
WORK = Path("F:/easy_live2d/psd_work")
OUT = Path("F:/easy_live2d/大肥鱼分层_v4.psd")

ORDER_TOP_TO_BOTTOM = [
    (0, "图层 15", None),
    (1, "图层 19", None),
    (2, "图层 14", "02_sleeve_r_filled.png"),
    (3, "图层 13", "03_sleeve_l_filled.png"),
    (4, "图层 9", "04_leg_l_filled.png"),
    (5, "图层 8", "05_leg_r_filled.png"),
    (6, "图层 7", "06_tail_cleaned.png"),
    (7, "图层 6", "07_headband_filled.png"),
    (9, "图层 4", None),
    (8, "图层 5", "08_face_filled.png"),
    (10, "脖子", "10_neck_filled.png"),
    (11, "呆毛", "11_ahoge_filled.png"),
    (12, "右耳", None),
    (13, "左耳", None),
    (14, "右手", None),
    (15, "左手", None),
    (16, "图层 18", "16_backhair_filled.png"),
]


def make_layer(name, image):
    array = np.asarray(image.convert("RGBA"))
    height, width = array.shape[:2]
    channels = {index: array[..., index] for index in range(3)}
    channels[-1] = array[..., 3]
    from pytoshop import tagged_block

    unicode_name = tagged_block.UnicodeLayerName(name=name)
    return ps_layers.LayerRecord(
        name=name,
        blocks=[unicode_name],
        top=0,
        left=0,
        bottom=height,
        right=width,
        channels={
            key: ps_layers.ChannelImageData(image=value, compression=0)
            for key, value in channels.items()
        },
        opacity=255,
        visible=True,
    )


def main():
    psd = pytoshop.PsdFile(num_channels=3, height=2935, width=1727, color_mode=ColorMode.rgb)
    composite = Image.new("RGBA", (1727, 2935), (0, 0, 0, 0))
    records = []
    for index, name, filled in reversed(ORDER_TOP_TO_BOTTOM):
        if filled:
            image = Image.open(WORK / filled)
        else:
            matches = list(INSPECT.glob(f"{index:02d}_*.png"))
            image = Image.open(matches[0])
        image = image.convert("RGBA")
        canvas = Image.new("RGBA", (1727, 2935), (0, 0, 0, 0))
        if filled and image.size == (1727, 2935):
            canvas = image
        else:
            from occlusion_fill import OFFSETS

            top, left = OFFSETS[index]
            canvas.paste(image, (left, top))
        records.append(make_layer(name, canvas))
        composite = Image.alpha_composite(composite, canvas)
    original = Image.open(INSPECT / "composite.png").convert("RGBA")
    orig_array = np.asarray(original).astype(np.float64)
    comp_array = np.asarray(composite).astype(np.float64)
    diff = np.abs(comp_array - orig_array).max(axis=-1)
    restore = (diff > 0) & (orig_array[..., 3] > 0)
    comp_array[restore] = orig_array[restore]
    comp_array[..., 3] = np.maximum(comp_array[..., 3], orig_array[..., 3])
    comp_array[orig_array[..., 3] == 0, 3] = 0
    composite = Image.fromarray(comp_array.astype(np.uint8), "RGBA")
    psd.layer_and_mask_info.layer_info.layer_records = records
    merged = np.asarray(composite)
    from pytoshop.image_data import ImageData

    psd.image_data = ImageData(channels=merged[..., :3].transpose(2, 0, 1))
    with open(OUT, "wb") as handle:
        psd.write(handle)
    composite.save(WORK / "v4_composite.png")
    original = Image.open(INSPECT / "composite.png").convert("RGBA")
    diff = np.abs(
        np.asarray(composite).astype(int) - np.asarray(original).astype(int)
    )
    visible_change = (diff.max(axis=-1) > 8) & (np.asarray(original)[..., 3] > 10)
    print("saved", OUT)
    print("visible changed px:", int(visible_change.sum()))


if __name__ == "__main__":
    main()

