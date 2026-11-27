import sys
from pathlib import Path

from psd_tools import PSDImage


def main():
    source = Path(sys.argv[1])
    output = Path(sys.argv[2])
    output.mkdir(parents=True, exist_ok=True)
    psd = PSDImage.open(source)
    print("canvas", psd.width, psd.height, "mode", psd.color_mode, "depth", psd.depth)
    for index, layer in enumerate(psd.descendants()):
        bbox = layer.bbox
        print(
            index,
            repr(layer.name),
            "group" if layer.is_group() else "layer",
            "visible" if layer.visible else "hidden",
            "bbox", bbox,
            "size", (bbox[2] - bbox[0], bbox[3] - bbox[1]),
            "opacity", layer.opacity,
            "blend", layer.blend_mode,
            "clip", layer.clipping_layer,
            "mask", layer.has_mask(),
        )
        if not layer.is_group():
            image = layer.composite()
            if image is not None:
                image.save(output / f"{index:02d}_{layer.name}.png")
    psd.composite().save(output / "composite.png")


if __name__ == "__main__":
    main()
