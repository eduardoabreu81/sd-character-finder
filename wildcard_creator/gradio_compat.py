"""What differs between the Gradio of Forge Neo (4.40) and the one of reForge (6.x), for the components used here.

- A Dataframe's height: `height` on Gradio 4, `max_height` on Gradio 6, which ignores `height` with a warning and
  lets the list grow with every row.
"""

import gradio as gr

try:
    GRADIO_MAJOR = int(gr.__version__.split(".")[0])
except (AttributeError, ValueError):
    GRADIO_MAJOR = 4


def list_height(pixels: int) -> dict:
    """The keyword that caps a Dataframe's height at `pixels` on this Gradio."""
    return {"max_height": pixels} if GRADIO_MAJOR >= 6 else {"height": pixels}
