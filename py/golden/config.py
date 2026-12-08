from dataclasses import asdict, dataclass


@dataclass
class Config:
    width: int = 960
    height: int = 256
    overlap: int = 64
    lane_width: int = 512
    seed: int = 20261203
    noise_sigma: float = 3.0
    bg_level: float = 0.30

    def __post_init__(self):
        assert self.width == 2 * self.lane_width - self.overlap, "width must equal 2*lane_width - overlap"

    def to_dict(self) -> dict:
        return asdict(self)
