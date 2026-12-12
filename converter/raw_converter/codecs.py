"""Target-selected pixel encoders. A plain encoder needs only a mapped mosaic."""
from dataclasses import dataclass
from typing import Protocol


class MosaicEncoder(Protocol):
    def encode(self, mosaic, work_dir, *, home) -> list[bytes]: ...


@dataclass
class Pana8Encoder:
    stripe_widths: list[int]
    stripe_lefts: list[int]
    huffman_table: list[int]

    def encode(self, mosaic, work_dir, *, home):
        from .native_engine import encode_pana8_stripes
        return encode_pana8_stripes(mosaic, self, work_dir, home=home)

    def encode_matrix(self, mosaic, geometry, info, matrix, size, inset, work_dir, *, home, **signal):
        """Optional fused path. No second pass over the full target mosaic."""
        from .native_engine import convert_and_encode_native
        return convert_and_encode_native(
            mosaic, geometry, info.black_by_site, info.bit_scale, info.src_ceiling, matrix,
            size, inset, self, work_dir, home=home, **signal)
