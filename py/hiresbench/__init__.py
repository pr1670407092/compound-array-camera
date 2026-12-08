"""Quantitative benchmark for array-camera correction/stitching methods."""

from .arraygen import ArrayConfig, load_canvas, make_array
from .metrics import psnr, ssim, registration_error, seam_error_step, peak_preservation

__all__ = [
    "ArrayConfig",
    "load_canvas",
    "make_array",
    "psnr",
    "ssim",
    "registration_error",
    "seam_error_step",
    "peak_preservation",
]
