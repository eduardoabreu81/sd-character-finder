"""
SD WebUI extension entry point for Wildcard Creator.
Registers the Wildcard Creator tab via script_callbacks.
"""
import os
import sys

import gradio as gr

# Ensure the extension root is on the path so wildcard_creator package is importable
_ext_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ext_dir not in sys.path:
    sys.path.insert(0, _ext_dir)

try:
    from modules import script_callbacks, shared

    from wildcard_creator import layout

    def on_before_ui():
        # Extra Networks: an empty "Character Finder" page next to Lora, which the UI moves into in the browser
        # (javascript/sdcf_layout.js), as Forge Neo's JSON Builder and Regional Boxes make theirs
        if not layout.in_extra_networks():
            return
        from modules.ui_extra_networks import ExtraNetworksPage, register_page

        class CharacterFinderPage(ExtraNetworksPage):
            """The Character Finder tab of Extra Networks: no cards, only the place the UI moves into."""

            def __init__(self):
                super().__init__("Character Finder")

            def create_item(self, *args, **kwargs):
                return

            def list_items(self):
                return []

        register_page(CharacterFinderPage())

    def on_ui_tabs():
        from wildcard_creator.ui import _build_characters_content
        from wildcard_creator.artist_tab import build_artist_tab
        import gradio as gr
        from pathlib import Path
        
        # Load CSS once at the top-level Blocks
        css_path = Path(__file__).resolve().parent.parent / "style.css"
        css_content = ""
        if css_path.exists():
            try:
                css_content = css_path.read_text(encoding="utf-8")
            except Exception:
                pass
        
        with gr.Blocks(elem_id="sdcf_main_blocks") as main_blocks:
            if css_content:
                gr.HTML(f"<style>{css_content}</style>")
            # sdcf_root is what moves into Extra Networks; data-layout tells javascript/sdcf_layout.js where it goes
            with gr.Column(elem_id="sdcf_root"):
                gr.HTML(f'<div id="sdcf_layout" data-layout="{"extra_networks" if layout.in_extra_networks() else "tab"}"></div>',
                        elem_classes=["sdcf-layout-marker"])
                with gr.Tabs():
                    with gr.Tab("Characters", id="tab_characters"):
                        _build_characters_content()
                    with gr.Tab("Artists", id="tab_artists"):
                        build_artist_tab()
        
        return [(main_blocks, "SD Character Finder", "sd_character_finder")]

    def on_ui_settings():
        section = ("sd_character_finder", "SD Character Finder")
        shared.opts.add_option(
            layout.OPTION,
            shared.OptionInfo(
                layout.LAYOUTS[0],
                "Where the Character Finder is",
                gr.Radio,
                {"choices": layout.LAYOUTS},
                section=section,
            ).info(
                "Own tab: a tab of its own, as before. Extra Networks: a Character Finder tab next to Lora in txt2img "
                "and img2img, where Send and Add write to that tab's prompt"
            ).needs_reload_ui(),
        )
        shared.opts.add_option(
            "sdcf_danbooru_login",
            shared.OptionInfo(
                "",
                "Danbooru login",
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_danbooru_api_key",
            shared.OptionInfo(
                "",
                "Danbooru API key (Optional)",
                section=section,
                component=gr.Textbox,
                component_args={"type": "password"},
            ),
        )
        shared.opts.add_option(
            "sdcf_animadex_token",
            shared.OptionInfo(
                "",
                "AnimaDex export token (personal — do not share). Leave empty to use the bundled catalogue.",
                section=section,
                component=gr.Textbox,
                component_args={"type": "password"},
            ),
        )
        shared.opts.add_option(
            "sdcf_animadex_site",
            shared.OptionInfo(
                "https://animadex.net",
                "AnimaDex site base URL",
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_search_limit",
            shared.OptionInfo(
                30,
                "Character results per page (max 30)",
                component=gr.Slider,
                component_args={"minimum": 5, "maximum": 30, "step": 1},
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_gallery_thumb_size",
            shared.OptionInfo(
                160,
                "Gallery thumbnail size (px)",
                component=gr.Slider,
                component_args={"minimum": 100, "maximum": 350, "step": 10},
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_gallery_columns",
            shared.OptionInfo(
                5,
                "Gallery cards per row",
                component=gr.Slider,
                component_args={"minimum": 2, "maximum": 12, "step": 1},
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_artist_gallery_thumb_size",
            shared.OptionInfo(
                260,
                "Artist gallery thumbnail size (px)",
                component=gr.Slider,
                component_args={"minimum": 150, "maximum": 450, "step": 10},
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_artist_gallery_columns",
            shared.OptionInfo(
                3,
                "Artist gallery cards per row",
                component=gr.Slider,
                component_args={"minimum": 1, "maximum": 6, "step": 1},
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_artist_search_limit",
            shared.OptionInfo(
                24,
                "Artist results per page",
                component=gr.Slider,
                component_args={"minimum": 6, "maximum": 48, "step": 6},
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_add_deduplicate",
            shared.OptionInfo(
                True,
                "Add to txt2img: Deduplicate incoming tags",
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_live_n_posts",
            shared.OptionInfo(
                120,
                "Live API: Number of posts to check",
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_live_top_n",
            shared.OptionInfo(
                40,
                "Live API: Number of top tags to return",
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_live_min_freq",
            shared.OptionInfo(
                0.08,
                "Live API: Minimum tag frequency",
                component=gr.Slider,
                component_args={"minimum": 0.0, "maximum": 1.0, "step": 0.01},
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_default_wildcards_path",
            shared.OptionInfo(
                "",
                "Default folder for exported wildcards (absolute path or relative to sd-webui root)",
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_scraper_rate_limit",
            shared.OptionInfo(
                1.0,
                "API rate limit (seconds between requests)",
                component=gr.Slider,
                component_args={"minimum": 0.0, "maximum": 10.0, "step": 0.1},
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_live_cache_ttl",
            shared.OptionInfo(
                1800,
                "Live API Cache TTL (seconds)",
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_debug_logging",
            shared.OptionInfo(
                False,
                "Enable debug logging",
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_catalog_auto_restore",
            shared.OptionInfo(
                True,
                (
                    "Automatically redownload the verified character catalogue "
                    "when validation fails"
                ),
                section=section,
            ),
        )
        shared.opts.add_option(
            "sdcf_catalog_redownload_on_startup",
            shared.OptionInfo(
                False,
                (
                    "Redownload the verified character catalogue on next UI startup "
                    "(one-shot)"
                ),
                section=section,
            ),
        )

    script_callbacks.on_before_ui(on_before_ui)
    script_callbacks.on_ui_tabs(on_ui_tabs)
    script_callbacks.on_ui_settings(on_ui_settings)

except Exception as e:
    print(f"[WildcardCreator] Failed to register tab: {e}")
