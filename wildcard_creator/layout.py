"""
Where the Character Finder is (Settings > SD Character Finder > Where the Character Finder is):

- "Own tab": a top-level tab of its own, as before; Send / Add write to txt2img's prompt and switch to txt2img.
- "Extra Networks": a "Character Finder" tab next to Lora in txt2img and img2img. The UI is still built once, in the
  top-level tab, and javascript/sdcf_layout.js moves it into the Extra Networks tab of txt2img or img2img, whichever
  is open, and hides the top-level tab's button; Send / Add write to the prompt of that tab and stay there.
"""

LAYOUTS = ["Own tab", "Extra Networks"]
OPTION = "sdcf_layout"


def current() -> str:
    """The place picked in Settings ("Own tab" outside the WebUI and for an unknown value)."""
    try:
        from modules import shared

        value = getattr(shared.opts, OPTION, LAYOUTS[0])
    except Exception:
        return LAYOUTS[0]
    return value if value in LAYOUTS else LAYOUTS[0]


def in_extra_networks() -> bool:
    return current() == LAYOUTS[1]


def target() -> str:
    """What Send / Add write to, as the buttons and messages name it."""
    return "prompt" if in_extra_networks() else "txt2img"
