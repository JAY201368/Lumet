"""Per-model selection of sensor fields in the common little-endian RW2 IFD."""
from dataclasses import dataclass


RGBTags = tuple[int, int, int]


@dataclass(frozen=True)
class Rw2Layout:
    iso: int
    maxima: RGBTags
    black: int | RGBTags
    wb_levels: RGBTags
    digital_gains: RGBTags | None = None
    wb_info: int | None = None
    ctemp: int | None = None
    distortion: int | None = None
    aberration: int | None = None
    style_field: str = 'PhotoStyle'

    def tag_names(self):
        names = {self.iso: 'root_iso'}
        for label, tags in (('sampling_max', self.maxima), ('black', self.black),
                            ('wb', self.wb_levels), ('digital_gain', self.digital_gains)):
            if isinstance(tags, int):
                names[tags] = label
            elif tags is not None:
                names.update((tag, f'{label}_{channel}') for tag, channel in zip(tags, 'rgb', strict=True))
        for tag, label in ((self.wb_info, 'wb_info'), (self.ctemp, 'ctemp_position'),
                           (self.distortion, 'distortion_info'), (self.aberration, 'aberration_info')):
            if tag is not None:
                names[tag] = label
        return names

    def decode(self, tags, fields):
        def scalar(tag):
            value = tags.get(tag)
            if type(value) is not int:
                raise ValueError(f'Missing or invalid RW2 tag 0x{tag:04x}')
            return value

        def rgb(group):
            return tuple(scalar(tag) for tag in group)

        def blob(tag):
            entry = tags.get(tag)
            return bytes.fromhex(entry['hex']) if isinstance(entry, dict) and 'hex' in entry else None

        if type(fields.get(self.style_field)) is not int:
            raise ValueError('Missing or unsupported source photo-style metadata')
        return dict(iso=scalar(self.iso), source_style=fields[self.style_field],
                    black_level=scalar(self.black) if isinstance(self.black, int) else rgb(self.black),
                    maxima=rgb(self.maxima), wb_levels=rgb(self.wb_levels),
                    digital_gains=rgb(self.digital_gains) if self.digital_gains is not None else None,
                    wb_info=blob(self.wb_info), ctemp_tag=tags.get(self.ctemp),
                    distortion_blob=blob(self.distortion), aberration_blob=blob(self.aberration))
