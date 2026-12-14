"""
ui.py — Gradio UI for the YAML Wildcard Creator SD WebUI extension.

One tab:
  🎭 Characters → browse canonical characters across Danbooru/e621/Anima,
                    send prompt tags directly to txt2img.

Entry points:
  build_ui()             – used by scripts/wildcard_creator.py (WebUI mode)
  build_standalone_ui()  – direct Gradio launch for local development
"""

from __future__ import annotations

import base64
import concurrent.futures
from collections import OrderedDict
import logging
import re
import html
from pathlib import Path
import socket
from urllib.parse import urlparse

import gradio as gr
import requests

from wildcard_creator.catalog_health import (
    CatalogRecoveryError,
    CatalogValidation,
    finalize_legacy_catalog_migration,
    prepare_runtime_catalog,
    redownload_catalog,
    validate_catalog,
)
from wildcard_creator.character_db import get_character_db
from wildcard_creator import layout
from wildcard_creator.gradio_compat import list_height
from wildcard_creator.danbooru import DanbooruDB
from wildcard_creator.utils.strings import normalize_wildcard_name
from wildcard_creator.favorites import get_favorites_db
from wildcard_creator.search_history import get_search_history_db


_GR_VERSION = getattr(gr, "__version__", "3.0.0")

def get_js_kw(js_script: str) -> dict:
    """Helper to maintain compat with Gradio 3 (_js) and Gradio 4 (js)."""
    return {"js": js_script} if int(str(_GR_VERSION).split(".")[0]) >= 4 else {"_js": js_script}


def _get_default_danbooru_auth() -> tuple[str, str]:
    """Read Danbooru credentials from WebUI Settings when available."""
    try:
        from modules import shared  # type: ignore
        login = str(getattr(shared.opts, "sdcf_danbooru_login", "") or "")
        api_key = str(getattr(shared.opts, "sdcf_danbooru_api_key", "") or "")
        return login, api_key
    except Exception:
        return "", ""


def _get_shared_opt(key: str, default):
    """Read a WebUI setting with a standalone-safe fallback."""
    try:
        from modules import shared  # type: ignore

        if hasattr(shared, "opts") and hasattr(shared.opts, key):
            return getattr(shared.opts, key)
    except Exception:
        pass
    return default


def _clear_redownload_on_startup_setting() -> None:
    """Consume the one-shot recovery setting when WebUI settings are available."""
    try:
        from modules import shared  # type: ignore

        setattr(shared.opts, "sdcf_catalog_redownload_on_startup", False)
        save_options = getattr(shared.opts, "save", None)
        config_filename = getattr(shared, "config_filename", None)
        if callable(save_options) and config_filename:
            save_options(config_filename)
    except Exception:
        pass


def _catalog_status_markdown(
    validation: CatalogValidation,
    recovery_note: str = "",
) -> str:
    if validation.ok:
        if recovery_note:
            return (
                "### ✅ Character catalogue ready\n\n"
                f"{recovery_note}"
            )
        return ""
    note = f"\n\n{recovery_note}" if recovery_note else ""
    return (
        "### ⚠️ Character catalogue problem detected\n\n"
        f"{validation.message}{note}\n\n"
        "Search is disabled until the verified catalogue is restored."
    )


# ---------------------------------------------------------------------------
# Tab -- Character Browser
# ---------------------------------------------------------------------------

def _build_characters_content():
    """Renders the character browser UI directly into the current Blocks context."""
    cdb = get_character_db()
    recovery_note = ""
    force_redownload = bool(
        _get_shared_opt("sdcf_catalog_redownload_on_startup", False)
    )
    auto_restore = bool(_get_shared_opt("sdcf_catalog_auto_restore", True))
    catalog_validation = (
        validate_catalog()
        if force_redownload
        else prepare_runtime_catalog(close_callback=cdb.close)
    )
    package_needs_recovery = (
        not catalog_validation.ok
        and not catalog_validation.code.startswith("runtime_")
    )
    if force_redownload or (package_needs_recovery and auto_restore):
        try:
            redownload_catalog()
            catalog_validation = prepare_runtime_catalog(close_callback=cdb.close)
            if catalog_validation.ok:
                recovery_note = "A verified copy was downloaded and activated."
            else:
                recovery_note = (
                    "A verified packaged copy was downloaded, but the private "
                    "runtime copy could not be prepared."
                )
        except CatalogRecoveryError as exc:
            recovery_note = f"Automatic recovery failed: {exc}"
            if force_redownload:
                catalog_validation = prepare_runtime_catalog(
                    close_callback=cdb.close
                )
        finally:
            if force_redownload:
                _clear_redownload_on_startup_setting()

    finalize_legacy_catalog_migration(catalog_validation)
    _populated = catalog_validation.ok and cdb.is_populated()
    _total = cdb.count() if _populated else 0
    _series_choices = ["All"] + [s for s, _ in cdb.list_series()] if _populated else ["All"]

    catalog_status = gr.Markdown(
        value=_catalog_status_markdown(catalog_validation, recovery_note),
        visible=not catalog_validation.ok or bool(recovery_note),
        elem_id="sdcf_catalog_status",
    )
    btn_catalog_redownload = gr.Button(
        (
            "↻ Retry catalogue preparation"
            if catalog_validation.code.startswith("runtime_")
            else "⬇️ Redownload verified catalogue"
        ),
        variant="primary",
        visible=not catalog_validation.ok,
        elem_id="sdcf_catalog_redownload",
    )

    def _redownload_catalog_action():
        yield (
            gr.update(
                value=(
                    "### ⏳ Restoring character catalogue\n\n"
                    "Preparing or downloading the verified database..."
                ),
                visible=True,
            ),
            gr.update(interactive=False),
        )
        try:
            packaged_validation = validate_catalog()
            downloaded = False
            if not packaged_validation.ok:
                redownload_catalog()
                downloaded = True
            validation = prepare_runtime_catalog(close_callback=cdb.close)
            if not validation.ok:
                raise CatalogRecoveryError(validation.message)
            finalize_legacy_catalog_migration(validation)
            action_note = (
                "A verified copy was downloaded and activated."
                if downloaded
                else "The verified runtime copy was prepared."
            )
            yield (
                gr.update(
                    value=_catalog_status_markdown(
                        validation,
                        (
                            f"{action_note} "
                            "Reload this tab to refresh all controls."
                        ),
                    ),
                    visible=True,
                ),
                gr.update(visible=False, interactive=True),
            )
        except CatalogRecoveryError as exc:
            failed_validation = validate_catalog()
            yield (
                gr.update(
                    value=_catalog_status_markdown(
                        failed_validation,
                        f"Recovery failed: {exc}",
                    ),
                    visible=True,
                ),
                gr.update(visible=True, interactive=True),
            )

    btn_catalog_redownload.click(
        _redownload_catalog_action,
        outputs=[catalog_status, btn_catalog_redownload],
    )

    def _discover_wildcard_dirs() -> tuple[list[str], dict[str, str]]:
        """
        Discover wildcard folders using Forge/A1111 conventions:
          1) <webui_root>/scripts/wildcards
          2) <webui_root>/extensions/*/wildcards
          3) shared.opts.wildcard_dir (sd-dynamic-prompts)
        Falls back to local repo scan in standalone mode.
        """
        repo_root = Path(__file__).resolve().parent.parent
        labels: list[str] = []
        label_to_path: dict[str, str] = {}
        seen: set[str] = set()

        webui_root: Path | None = None

        def _label_for(path_obj: Path) -> str:
            try:
                if webui_root:
                    rel = path_obj.relative_to(webui_root)
                    return str(rel).replace("\\", "/")
            except Exception:
                pass
            return str(path_obj).replace("\\", "/")

        def _add_dir(path_like):
            if not path_like:
                return
            p = Path(path_like).expanduser()
            try:
                p = p.resolve()
            except Exception:
                pass
            key = str(p)
            if key in seen:
                return
            seen.add(key)
            label = _label_for(p)
            labels.append(label)
            label_to_path[label] = key

        try:
            from modules import shared  # type: ignore

            try:
                from modules import paths_internal as _paths_internal  # type: ignore
                script_path = getattr(_paths_internal, "script_path", "")
                if script_path:
                    webui_root = Path(script_path).resolve()
            except Exception:
                webui_root = None

            try:
                from modules import shared_paths as _shared_paths  # type: ignore

                # 1) Main scripts wildcard folder
                _add_dir(getattr(_shared_paths, "WILDCARD_PATH", None))

                # 2) Extension wildcard folders
                find_ext = getattr(_shared_paths, "find_ext_wildcard_paths", None)
                if callable(find_ext):
                    for ext_wc in find_ext():
                        _add_dir(ext_wc)
                else:
                    ext_path = getattr(_shared_paths, "EXT_PATH", None)
                    if ext_path:
                        for ext_wc in Path(ext_path).glob("*/wildcards"):
                            _add_dir(ext_wc)
            except Exception:
                # Fallback for environments without shared_paths helper
                try:
                    from modules import paths_internal as _paths_internal  # type: ignore
                    extensions_dir = getattr(_paths_internal, "extensions_dir", "")
                    if extensions_dir:
                        for ext_wc in Path(extensions_dir).glob("*/wildcards"):
                            _add_dir(ext_wc)
                    if webui_root:
                        _add_dir(webui_root / "scripts" / "wildcards")
                except Exception:
                    pass

            # 3) sd-dynamic-prompts custom wildcard_dir if configured
            custom_wildcard_dir = str(getattr(shared.opts, "wildcard_dir", "") or "").strip()
            if custom_wildcard_dir:
                _add_dir(custom_wildcard_dir)

        except Exception:
            # Standalone/local fallback
            for p in sorted(repo_root.rglob("wildcards")):
                if p.is_dir():
                    _add_dir(p)

        
        # Always ensure a local 'wildcards' folder exists inside the extension as a reliable fallback
        local_wc = repo_root / "wildcards"
        local_wc.mkdir(parents=True, exist_ok=True)
        _add_dir(local_wc)

        return labels, label_to_path

    _wildcard_dirs, _wildcard_dir_map = _discover_wildcard_dirs()


    def _load_favorites_initial() -> list[dict]:
        fav_ids: list[int] = []
        fav_file = Path(__file__).resolve().parent.parent / "data" / "favorites.json"
        try:
            if fav_file.exists():
                import json
                raw = json.loads(fav_file.read_text("utf-8"))
                if isinstance(raw, list):
                    fav_ids = [int(v) for v in raw if str(v).isdigit()]
        except Exception:
            fav_ids = []

        if not fav_ids:
            try:
                fav_ids = sorted(get_favorites_db().get_all())
            except Exception:
                fav_ids = []

        if not fav_ids:
            return []

        fav_list, _ = cdb.search("", favorites_list=fav_ids, limit=len(fav_ids))
        return fav_list

    def _render_initial_favorites_gallery(results_list: list[dict]) -> str:
        if not results_list:
            return "<div class='sdcf-char-gallery'><div class='civmodellist'><p style='color:#888;font-size:0.85em;padding:16px'>No characters to display.</p></div></div>"

        cards_html: list[str] = []
        for idx, item in enumerate(results_list):
            img_src = item.get("image_url") or "https://fakeimg.pl/400x400/282828/eae0d0/?text=No+Preview"
            name = item.get("name", "")
            source = item.get("source", "danbooru")

            safe_img = html.escape(str(img_src or ""), quote=True)
            safe_name = html.escape(str(name or ""))
            safe_source = html.escape(str(source or "danbooru"))
            onclick_js = (
                "const app=(window.gradioApp?window.gradioApp():document);"
                "const input=app.querySelector('#sdcf_fav_select_idx textarea, #sdcf_fav_select_idx input');"
                "if(!input){return false;}"
                f"input.value='{idx}';"
                "input.dispatchEvent(new Event('input',{bubbles:true}));"
                "input.dispatchEvent(new Event('change',{bubbles:true}));"
                "return false;"
            )
            safe_onclick = html.escape(onclick_js, quote=True)

            cards_html.append(
                f"""
                <div class='civmodelcard' role='button' tabindex='0' onclick="{safe_onclick}" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();this.click();}}">
                    <figure>
                        <div class='sdcf-badge sdcf-badge-favorite'>favorite</div>
                        <div class='sdcf-badge sdcf-badge-{safe_source}'>{safe_source}</div>
                        <img src='{safe_img}' alt='{safe_name}' loading='lazy' />
                        <figcaption>{safe_name}</figcaption>
                    </figure>
                </div>
                """
            )

        return "<div class='sdcf-char-gallery'><div class='civmodellist'>" + "".join(cards_html) + "</div></div>"

    _initial_favorites = _load_favorites_initial()
    _initial_favorites_df = [[r.get("name", ""), r.get("series", "") or "", r.get("source", "danbooru"), str(r.get("rank", ""))] for r in _initial_favorites]
    _initial_favorites_gallery = _render_initial_favorites_gallery(_initial_favorites)

    def _load_recent_initial() -> list[dict]:
        recent_file = Path(__file__).resolve().parent.parent / "data" / "recent_viewed.json"
        try:
            if recent_file.exists():
                import json
                raw = json.loads(recent_file.read_text("utf-8"))
                if isinstance(raw, list):
                    return [item for item in raw if isinstance(item, dict)]
        except Exception:
            pass
        return []

    def _render_card_badges(item: dict, is_favorite: bool = False) -> str:
        sources = item.get("sources") or []
        if not sources:
            combination = str(item.get("source_combination") or "")
            sources = [
                value
                for value in combination.split("+")
                if value in {"danbooru", "e621", "anima"}
            ]
        if not sources:
            sources = [item.get("source", "danbooru")]

        source_badges = "".join(
            (
                f"<span class='sdcf-badge sdcf-badge-{html.escape(str(source))}'>"
                f"{html.escape(str(source))}</span>"
            )
            for source in sources
        )
        flags: list[str] = []
        if item.get("exclusive_source"):
            status = item.get("exclusivity_status")
            label = (
                "exclusive"
                if status == "reviewed"
                else f"{item['exclusive_source']} only"
            )
            badge_class = (
                "sdcf-badge-exclusive"
                if status == "reviewed"
                else "sdcf-badge-source-only"
            )
            flags.append(
                f"<span class='sdcf-badge {badge_class}'>"
                f"{html.escape(label)}</span>"
            )
        if item.get("is_variation"):
            flags.append(
                "<span class='sdcf-badge sdcf-badge-variation'>variation</span>"
            )
        if is_favorite:
            flags.append(
                "<span class='sdcf-badge sdcf-badge-favorite'>favorite</span>"
            )
        flag_html = (
            f"<div class='sdcf-card-flag-badges'>{''.join(flags)}</div>"
            if flags
            else ""
        )
        return (
            f"<div class='sdcf-card-source-badges'>{source_badges}</div>"
            f"{flag_html}"
        )

    def _render_initial_recent_gallery(results_list: list[dict]) -> str:
        if not results_list:
            return "<div class='sdcf-char-gallery'><div class='civmodellist'><p style='color:#888;font-size:0.85em;padding:16px'>No characters to display.</p></div></div>"

        cards_html: list[str] = []
        for idx, item in enumerate(results_list):
            img_src = item.get("image_url") or "https://fakeimg.pl/400x400/282828/eae0d0/?text=No+Preview"
            name = item.get("name", "")
            safe_img = html.escape(str(img_src or ""), quote=True)
            safe_name = html.escape(str(name or ""))
            badges_html = _render_card_badges(item)
            onclick_js = (
                "const app=(window.gradioApp?window.gradioApp():document);"
                "const input=app.querySelector('#sdcf_recent_select_idx textarea, #sdcf_recent_select_idx input');"
                "if(!input){return false;}"
                f"input.value='{idx}';"
                "input.dispatchEvent(new Event('input',{bubbles:true}));"
                "input.dispatchEvent(new Event('change',{bubbles:true}));"
                "return false;"
            )
            safe_onclick = html.escape(onclick_js, quote=True)

            cards_html.append(
                f"""
                <div class='civmodelcard' role='button' tabindex='0' onclick="{safe_onclick}" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();this.click();}}">
                    <figure>
                        {badges_html}
                        <img src='{safe_img}' alt='{safe_name}' loading='lazy' />
                        <figcaption>{safe_name}</figcaption>
                    </figure>
                </div>
                """
            )

        return "<div class='sdcf-char-gallery'><div class='civmodellist'>" + "".join(cards_html) + "</div></div>"

    _initial_recent = _load_recent_initial()
    _initial_recent_df = [[r.get("name", ""), r.get("series", "") or "", r.get("source", "danbooru"), str(r.get("rank", ""))] for r in _initial_recent]
    _initial_recent_gallery = _render_initial_recent_gallery(_initial_recent)

    # Layout: the list (search, filters, results) | the character card | the picture. style.css lays the three columns
    # out by the room there is: side by side, the picture above the card beside the list, or on a phone the list and,
    # on a tap, the card (javascript/sdcf_layout.js)
    with gr.Row(elem_id="sdcf_char_layout", elem_classes=["sdcf-layout"]):
        with gr.Column(min_width=0, elem_classes=["sdcf-col-list"]):
            with gr.Row(elem_id="sdcf_character_search_controls", elem_classes=["sdcf-searchbar"]):
                char_search = gr.Textbox(
                    label="Search",
                    show_label=False,
                    placeholder=f"Search {_total:,} characters: name, alias, tag or work",
                    lines=1,
                    scale=4,
                    interactive=_populated,
                    elem_id="sdcf_char_search"
                )
                btn_char_search = gr.Button(
                    "🔍 Search",
                    variant="primary",
                    interactive=_populated,
                    scale=1,
                    min_width=90,
                    elem_id="sdcf_btn_search",
                )
            with gr.Accordion("Filters", open=False, elem_id="sdcf_character_filter_controls", elem_classes=["sdcf-filters"]):
                char_series = gr.Dropdown(
                    label="Franchise / Work",
                    choices=_series_choices,
                    value="All",
                    interactive=True,
                    elem_id="sdcf_char_series"
                )
                source_filter = gr.Radio(
                    label="Source",
                    choices=["all", "danbooru", "e621", "anima"],
                    value="all",
                    interactive=True,
                    elem_id="sdcf_source_filter"
                )
                with gr.Row():
                    tag_status_filter = gr.Dropdown(
                        label="Danbooru availability",
                        choices=["All", "Missing Danbooru Tag", "Has Danbooru Tag"],
                        value="All",
                        interactive=True,
                        min_width=160,
                        elem_id="sdcf_tag_status_filter"
                    )
                    exclusive_filter = gr.Dropdown(
                        label="Availability",
                        choices=[
                            "All",
                            "Reviewed exclusive",
                            "Danbooru only",
                            "e621 only",
                            "Anima only",
                            "Multiple sources",
                        ],
                        value="All",
                        interactive=True,
                        min_width=160,
                        elem_id="sdcf_exclusive_filter",
                    )
                favorites_only = gr.Checkbox(
                    label="❤️ Favorites Only",
                    value=False,
                    interactive=True,
                    elem_id="sdcf_favorites_only_chk",
                )
                recent_searches = gr.Dropdown(
                    label="Recent Searches",
                    choices=get_search_history_db().get_all(),
                    value=None,
                    interactive=True,
                    elem_id="sdcf_recent_searches"
                )
                with gr.Row():
                    btn_char_clear_search = gr.Button(
                        "✖ Clear Search",
                        size="sm",
                        elem_id="sdcf_btn_clear_search",
                    )
                    btn_char_reset = gr.Button(
                        "✖ Clear All",
                        size="sm",
                        elem_id="sdcf_btn_clear_all",
                    )

            current_page_state = gr.State(1)
            total_pages_state = gr.State(1)

            # Results Area
            with gr.Tabs(elem_classes=["sdcf-result-tabs"]):
                with gr.Tab("🔍 Results", id="tab_search"):
                    with gr.Tabs(elem_classes=["sdcf-view-tabs"]):
                        with gr.Tab("List", id="tab_list"):
                            char_results = gr.Dataframe(
                                headers=["name", "series", "source", "rank"],
                                datatype=["str", "str", "str", "number"],
                                show_label=False,
                                interactive=False,
                                wrap=False,
                                line_breaks=False,
                                **list_height(600),
                                row_count=(30, "fixed"),
                                elem_id="sdcf_char_results",
                                elem_classes=["sdcf-list-df"],
                            )
                        with gr.Tab("Gallery", id="tab_gallery"):
                            char_gallery = gr.HTML(
                                value="<div id='sdcf_char_gallery_html' class='sdcf-char-gallery'><div class='civmodellist'></div></div>",
                                label="Results",
                                elem_id="sdcf_char_gallery_html",
                            )
                            gallery_click_idx = gr.Textbox(value="-1", visible=False, elem_id="sdcf_gallery_click_idx")

                    with gr.Row(elem_classes=["sdcf-pager"]):
                        btn_prev_page_bot = gr.Button("◀", interactive=True, size="sm", min_width=40)
                        page_jump_bot = gr.Number(value=1, label="Page", precision=0, show_label=False, min_width=50)
                        page_indicator_bot = gr.Markdown("<div style='text-align: center; margin-top: 8px;'>Page 1 of 1</div>")
                        btn_next_page_bot = gr.Button("▶", interactive=True, size="sm", min_width=40)

                with gr.Tab("🕒 Recent", id="tab_recent"):
                    recent_page_state = gr.State(1)
                    with gr.Row():
                        recent_save_session = gr.Checkbox(label="Save between sessions", value=True)
                        btn_clear_recent = gr.Button("🗑️ Clear History", size="sm")
                    with gr.Tabs(elem_classes=["sdcf-view-tabs"]):
                        with gr.Tab("List", id="tab_recent_list"):
                            recent_results_df = gr.Dataframe(
                                headers=["name", "series", "source", "rank"],
                                datatype=["str", "str", "str", "number"],
                                value=_initial_recent_df,
                                show_label=False,
                                interactive=False,
                                wrap=False,
                                line_breaks=False,
                                **list_height(600),
                                row_count=(30, "fixed"),
                                elem_classes=["sdcf-list-df"],
                            )
                        with gr.Tab("Gallery", id="tab_recent_gallery"):
                            recent_html = gr.HTML(value=_initial_recent_gallery)
                    recent_select_idx = gr.Textbox(value="-1", visible=False, elem_id="sdcf_recent_select_idx")
                    with gr.Row(elem_classes=["sdcf-pager"]):
                        btn_prev_recent = gr.Button("◀", interactive=True, size="sm", min_width=40)
                        page_indicator_recent = gr.Markdown("<div style='text-align: center; margin-top: 8px;'>Page 1 of 1</div>")
                        btn_next_recent = gr.Button("▶", interactive=True, size="sm", min_width=40)

                with gr.Tab("❤️ Favorites", id="tab_favorites"):
                    # Hidden trigger used for automatic initial load and internal refreshes.
                    btn_refresh_favs = gr.Button("↻ Refresh Favorites", visible=True, elem_id="sdcf_fav_refresh_btn", elem_classes=["sdcf-hidden-trigger"])
                    with gr.Tabs(elem_classes=["sdcf-view-tabs"]):
                        with gr.Tab("List", id="tab_fav_list"):
                            fav_results_df = gr.Dataframe(
                                headers=["name", "series", "source", "rank"],
                                datatype=["str", "str", "str", "number"],
                                value=_initial_favorites_df,
                                show_label=False,
                                interactive=False,
                                wrap=False,
                                line_breaks=False,
                                **list_height(600),
                                row_count=(30, "fixed"),
                                elem_classes=["sdcf-list-df"],
                            )
                        with gr.Tab("Gallery", id="tab_fav_gallery"):
                            fav_html = gr.HTML(value=_initial_favorites_gallery)
                    fav_select_idx = gr.Textbox(value="-1", visible=False, elem_id="sdcf_fav_select_idx")

            char_results_state = gr.State([])  # full result list (with tags/image_url)
            recent_chars_state = gr.State(_initial_recent)   # list of {name, series, id, tags, danbooru_tag, image_url}
            fav_chars_state = gr.State(_initial_favorites)      # list for favorites

        # Character card
        with gr.Column(min_width=0, elem_classes=["sdcf-col-card"]):
            with gr.Row(elem_classes=["sdcf-card-head"]):
                char_name_out = gr.Textbox(
                    label="Character",
                    show_label=False,
                    placeholder="Pick a character from the list",
                    interactive=False,
                    lines=1,
                    scale=4,
                    elem_id="sdcf_char_name",
                )
                btn_favorite_toggle = gr.Button("🤍 Favorite", size="sm", scale=1, min_width=96, elem_id="sdcf_btn_favorite")
            char_series_out = gr.Textbox(
                label="Franchise / Work",
                show_label=False,
                interactive=False,
                lines=1,
                elem_id="sdcf_char_series_out",
            )
            representation_source = gr.Radio(
                label="Representation source",
                choices=[],
                value=None,
                interactive=True,
                visible=False,
                elem_id="sdcf_representation_source",
            )
            char_tags_out = gr.Textbox(label="Prompt tags", lines=4, interactive=True, elem_id="char_finder_tags_out")
            with gr.Row(elem_classes=["sdcf-actions"]):
                btn_char_send = gr.Button("➡️ Send to Generate", variant="primary", size="lg")
                btn_char_add = gr.Button(f"➕ Add to {layout.target()}", size="lg")
            with gr.Row(elem_classes=["sdcf-secondary-actions"]):
                btn_char_copy = gr.Button("📋 Copy Tags", size="sm")
                btn_char_save_prompt = gr.Button("💾 Save prompt", size="sm")
                btn_char_reset_prompt = gr.Button("↩ Source prompt", size="sm")
            char_selected_id = gr.State(None)
            char_selected_state = gr.State({})
            char_send_status = gr.Textbox(visible=True, interactive=False, show_label=False, label="Status",
                                          elem_classes=["sdcf-status"])

            with gr.Accordion("Extra tags (Danbooru)", open=False, elem_classes=["sdcf-card-section"]):
                with gr.Row():
                    btn_extra_fetch = gr.Button("⬇️ Fetch live tags", variant="secondary")
                    btn_extra_apply = gr.Button("✅ Apply extras", variant="secondary")

                extra_tag_character = gr.CheckboxGroup(label="Character", choices=[], interactive=True, visible=False)
                extra_tag_copyright = gr.CheckboxGroup(label="Copyright/Series", choices=[], interactive=True, visible=False)
                extra_tag_general = gr.CheckboxGroup(label="General", choices=[], interactive=True, visible=False)
                extra_tag_artist = gr.CheckboxGroup(label="Artist", choices=[], interactive=True, visible=False)
                extra_tag_meta = gr.CheckboxGroup(label="Meta", choices=[], interactive=True, visible=False)
                extra_tags_meta = gr.State({})

            with gr.Accordion("Advanced", open=False, elem_classes=["sdcf-card-section"]):
                with gr.Row():
                    char_danbooru_tag_out = gr.Textbox(
                        label="Canonical tag / trigger",
                        lines=1,
                        interactive=True,
                        scale=3,
                        placeholder="e.g. rosalina (mario)",
                    )
                    btn_char_save_tag = gr.Button("💾 Save lookup tag", size="sm", scale=1, min_width=120)
                with gr.Row():
                    wildcard_name = gr.Textbox(
                        label="Wildcard name (.txt)",
                        placeholder="e.g. sakura_street_fighter",
                        lines=1,
                    )
                    wildcard_target_dir = gr.Dropdown(
                        label="Target wildcards folder",
                        choices=_wildcard_dirs,
                        value=_wildcard_dirs[0] if _wildcard_dirs else None,
                        interactive=len(_wildcard_dirs) > 1,
                        visible=len(_wildcard_dirs) > 1,
                    )
                    btn_export_wildcard_txt = gr.Button("💾 Save TXT wildcard")
                wildcard_dir_map_state = gr.State(_wildcard_dir_map)

        with gr.Column(min_width=0, elem_classes=["sdcf-col-image"]):
            # on a phone: back to the list, and the character before or after the selected one
            gr.HTML(
                "<div class='sdcf-mobile-nav'>"
                "<button type='button' class='sdcf-back'>← Results</button>"
                "<span class='sdcf-step'><button type='button' class='sdcf-prev' aria-label='Previous character'>‹</button>"
                "<button type='button' class='sdcf-next' aria-label='Next character'>›</button></span>"
                "</div>",
                elem_classes=["sdcf-mobile-nav-wrap"],
            )
            char_image = gr.HTML(
                value="<div class='sdcf-preview-empty'>No preview</div>",
                label="Preview",
                elem_id="sdcf_char_preview",
            )

    # ----- Events -----

    def get_shared_opt(key: str, default):
        try:
            from modules import shared
            if hasattr(shared, "opts") and hasattr(shared.opts, key):
                return getattr(shared.opts, key)
        except Exception:
            pass
        return default

    add_deduplicate_state = gr.State(bool(get_shared_opt("sdcf_add_deduplicate", True)))

    http_session = requests.Session()
    http_session.headers.update({"User-Agent": "SDCharacterFinder/1.0"})
    cover_data_uri_cache: OrderedDict[str, str] = OrderedDict()
    COVER_DATA_URI_CACHE_MAX = 500

    def _cache_get_data_uri(cache_key: str) -> str | None:
        val = cover_data_uri_cache.get(cache_key)
        if val is not None:
            cover_data_uri_cache.move_to_end(cache_key)
        return val

    def _cache_set_data_uri(cache_key: str, data_uri: str) -> None:
        cover_data_uri_cache[cache_key] = data_uri
        cover_data_uri_cache.move_to_end(cache_key)
        while len(cover_data_uri_cache) > COVER_DATA_URI_CACHE_MAX:
            cover_data_uri_cache.popitem(last=False)

    def do_search(
        query,
        series,
        tag_status,
        source,
        exclusive,
        favorites_only,
        page,
        recent_chars,
        recent_page,
    ):
        query = (query or "").strip()
        series = (series or "All").strip() or "All"
        tag_status = (tag_status or "All").strip() or "All"
        source = (source or "all").strip() or "all"
        exclusive = (exclusive or "All").strip() or "All"
        raw_limit = get_shared_opt("sdcf_search_limit", 30)
        raw_thumb_size = get_shared_opt("sdcf_gallery_thumb_size", 160)
        raw_gallery_columns = get_shared_opt("sdcf_gallery_columns", 5)
        try:
            limit = int(raw_limit)
        except Exception:
            limit = 30
        limit = max(1, min(limit, 30))
        try:
            thumb_size = int(raw_thumb_size)
        except Exception:
            thumb_size = 160
        thumb_size = max(100, min(thumb_size, 350))
        try:
            gallery_columns = int(raw_gallery_columns)
        except Exception:
            gallery_columns = 5
        gallery_columns = max(2, min(gallery_columns, 12))
        mobile_columns = min(gallery_columns, 3)
        
        try:
            favs = list(get_favorites_db().get_all()) if favorites_only else None
            offset = (page - 1) * limit
            results, total = cdb.search(
                query,
                series_filter=series if series != "All" else None,
                tag_status_filter=tag_status,
                source_filter=source,
                exclusive_filter=exclusive,
                favorites_list=favs,
                limit=limit,
                offset=offset,
            )
            table = _render_list_df(results)
            gallery_html = _render_gallery_html(results, "sdcf_gallery_click_idx")
            
            total_pages = max(1, (total + limit - 1) // limit)
            page_text = f"<div style='text-align: center; margin-top: 8px;'>Page {page} of {total_pages} ({total} results)</div>"

            if query:
                get_search_history_db().add(query)

            # Auto-select the first result
            if results:
                card_outputs = _select_by_index(results, 0)
                updated_recents = _push_recent(results[0], recent_chars, True)
            else:
                card_outputs = _select_by_index([], 0)
                updated_recents = recent_chars

            recent_table, recent_gallery, recent_indicator, new_recent_page = _render_recent_page(updated_recents, recent_page)

            return (
                table,
                gr.update(value=gallery_html),
                results,
                page,
                total_pages,
                page,
                gr.update(value=page_text),
                gr.update(choices=get_search_history_db().get_all()),
                *card_outputs,
                updated_recents,
                recent_table,
                recent_gallery,
                new_recent_page,
                gr.update(value=recent_indicator)
            )
        except Exception as e:
            import traceback
            traceback.print_exc()
            return (
                [],
                gr.update(value="<div id='sdcf_char_gallery_html'><div class='civmodellist'></div></div>"),
                [],
                1,
                1,
                1,
                gr.update(value="<div style='text-align: center; margin-top: 8px;'>Error</div>"),
                gr.update(),
                "<div class='sdcf-preview-empty'>No preview</div>",
                "",
                "",
                "",
                _prompt_update(""),
                None,
                "",
                "🤍 Favorite",
                gr.update(choices=[], value=None, visible=False),
                {},
                recent_chars,
                _render_list_df(recent_chars[:30]),
                _render_gallery_html(recent_chars[:30], "sdcf_recent_select_idx"),
                recent_page,
                gr.update(value="<div style='text-align: center; margin-top: 8px;'>Error</div>")
            )

    def jump_page_action(
        query,
        series,
        tag_status,
        source,
        exclusive,
        favorites_only,
        page,
        total_pages,
        recent_chars,
        recent_page,
    ):
        try:
            new_page = int(float(page))
        except Exception:
            new_page = 1
        new_page = max(1, min(total_pages, new_page))
        return do_search(
            query,
            series,
            tag_status,
            source,
            exclusive,
            favorites_only,
            new_page,
            recent_chars,
            recent_page,
        )

    def load_recent_search(
        recent_val,
        series,
        tag_status,
        source,
        exclusive,
        favorites_only,
        recent_chars,
        recent_page,
    ):
        query = recent_val or ""
        res = do_search(
            query,
            series,
            tag_status,
            source,
            exclusive,
            favorites_only,
            1,
            recent_chars,
            recent_page,
        )
        return (gr.update(value=query),) + res

    def search_first_page(
        query,
        series,
        tag_status,
        source,
        exclusive,
        favorites_only,
        recent_chars,
        recent_page,
    ):
        return do_search(
            query,
            series,
            tag_status,
            source,
            exclusive,
            favorites_only,
            1,
            recent_chars,
            recent_page,
        )

    def prev_page_action(
        query,
        series,
        tag_status,
        source,
        exclusive,
        favorites_only,
        page,
        recent_chars,
        recent_page,
    ):
        new_page = max(1, page - 1)
        return do_search(
            query,
            series,
            tag_status,
            source,
            exclusive,
            favorites_only,
            new_page,
            recent_chars,
            recent_page,
        )

    def next_page_action(
        query,
        series,
        tag_status,
        source,
        exclusive,
        favorites_only,
        page,
        total_pages,
        recent_chars,
        recent_page,
    ):
        new_page = min(total_pages, page + 1)
        return do_search(
            query,
            series,
            tag_status,
            source,
            exclusive,
            favorites_only,
            new_page,
            recent_chars,
            recent_page,
        )

    def do_clear_search():
        return (
            gr.update(value=""),
            gr.update(value="All"),
            gr.update(value="All"),
            gr.update(value="all"),
            gr.update(value="All"),
            gr.update(value=False),
            gr.update(value=None),
        )

    def do_reset_search():
        return (
            gr.update(value=""),          # char_search
            gr.update(value="All"),        # char_series
            gr.update(value="All"),        # tag_status_filter
            gr.update(value="all"),       # source_filter
            gr.update(value="All"),        # exclusive_filter
            gr.update(value=False),        # favorites_only
            gr.update(value=[]),           # char_results
            gr.update(value="<div id='sdcf_char_gallery_html'><div class='civmodellist'></div></div>"),  # char_gallery
            [],                            # char_results_state
            1,                             # current_page_state
            1,                             # total_pages_state
            1,                             # page_jump_bot
            gr.update(value="<div style='text-align: center; margin-top: 8px;'>Page 1 of 1</div>"),  # page_indicator_bot
            gr.update(value=None),         # recent_searches
            gr.update(value="<div class='sdcf-preview-empty'>No preview</div>"),  # char_image
            gr.update(value=""),           # char_name_out
            gr.update(value=""),           # char_series_out
            gr.update(value=""),           # char_danbooru_tag_out
            gr.update(value=""),           # char_tags_out
            None,                          # char_selected_id
            gr.update(value="🤍 Favorite"), # btn_favorite_toggle
            gr.update(choices=[], value=None, visible=False),  # representation_source
            {},                            # char_selected_state
            gr.update(value=""),           # char_send_status
            gr.update(value=""),           # wildcard_name
            gr.update(choices=[], value=[], visible=False),  # extra_tag_character
            gr.update(choices=[], value=[], visible=False),  # extra_tag_copyright
            gr.update(choices=[], value=[], visible=False),  # extra_tag_general
            gr.update(choices=[], value=[], visible=False),  # extra_tag_artist
            gr.update(choices=[], value=[], visible=False),  # extra_tag_meta
            {},                            # extra_tags_meta
        )

    def _render_list_df(results_list: list) -> list:
        return [
            [
                row.get("name", ""),
                row.get("series", "") or "",
                row.get("source_combination") or row.get("source", "danbooru"),
                str(row.get("rank", "")),
            ]
            for row in results_list
        ]

    def _render_recent_page(recent_chars, page):
        limit = get_shared_opt("sdcf_search_limit", 30)
        try: limit = int(limit)
        except Exception: limit = 30
        limit = max(1, min(limit, 30))
        
        total = len(recent_chars)
        total_pages = max(1, (total + limit - 1) // limit)
        page = max(1, min(page, total_pages))
        
        offset = (page - 1) * limit
        page_data = recent_chars[offset:offset+limit]
        
        table = _render_list_df(page_data)
        gallery = _render_gallery_html(page_data, "sdcf_recent_select_idx", global_offset=offset)
        
        indicator = f"<div style='text-align: center; margin-top: 8px;'>Page {page} of {total_pages}</div>"
        return table, gallery, indicator, page

    def _render_gallery_html(results_list: list, target_idx_elem_id="sdcf_gallery_click_idx", global_offset=0) -> str:
        if not results_list:
            return "<div class='sdcf-char-gallery'><div class='civmodellist'><p style='color:#888;font-size:0.85em;padding:16px'>No characters to display.</p></div></div>"

        raw_thumb_size = get_shared_opt("sdcf_gallery_thumb_size", 160)
        raw_gallery_columns = get_shared_opt("sdcf_gallery_columns", 5)
        try: thumb_size = int(raw_thumb_size)
        except Exception: thumb_size = 160
        thumb_size = max(100, min(thumb_size, 350))
        
        try: gallery_columns = int(raw_gallery_columns)
        except Exception: gallery_columns = 5
        gallery_columns = max(2, min(gallery_columns, 12))
        mobile_columns = min(gallery_columns, 3)

        repo_root = Path(__file__).resolve().parent.parent
        covers_dir = repo_root / "data" / "covers"
        covers_dir.mkdir(parents=True, exist_ok=True)
        
        def _is_safe_url(url: str) -> bool:
            """Validate URL against SSRF: allowlisted hosts only, no private IPs."""
            try:
                parsed = urlparse(url)
                if parsed.scheme not in {"http", "https"}:
                    return False
                hostname = parsed.hostname
                if not hostname:
                    return False
                # Allowlist of trusted domains
                allowed_suffixes = (
                    ".donmai.us",
                    ".e621.net",
                    "e621.net",
                    "downloadmost.com",
                    "blobs.animadex.net",
                )
                if not any(hostname == s or hostname.endswith(s) for s in allowed_suffixes):
                    return False
                # Reject private/link-local IPs even if disguised as hostname
                try:
                    addr_info = socket.getaddrinfo(hostname, None)
                    for _, _, _, _, sockaddr in addr_info:
                        ip = sockaddr[0]
                        if ip.startswith("127.") or ip.startswith("10.") or ip.startswith("192.168.") or ip.startswith("169.254."):
                            return False
                        if ip.startswith("172."):
                            parts = ip.split(".")
                            if len(parts) >= 2 and 16 <= int(parts[1]) <= 31:
                                return False
                        if ":" in ip:
                            # IPv6 loopback or link-local
                            if ip.startswith("::1") or ip.startswith("fe80:") or ip.startswith("fc") or ip.startswith("fd"):
                                return False
                except Exception:
                    # If DNS resolution fails, be permissive only for known CDNs
                    pass
                return True
            except Exception:
                return False

        def fetch_one(r):
            url = r.get("image_url")
            char_id = r.get("id")
            name = r.get("name", "")
            src_val = r.get("source", "danbooru")
            representation_id = r.get("representation_id")
            if not url or not char_id:
                return ("https://fakeimg.pl/400x400/282828/eae0d0/?text=No+Preview", name, src_val)

            cache_key = str(representation_id or f"{char_id}:{src_val}")
            cached_data_uri = _cache_get_data_uri(cache_key)
            if cached_data_uri:
                return (cached_data_uri, name, src_val)
            
            cov_path = covers_dir / f"v2_{cache_key.replace(':', '_')}.jpg"
            if not cov_path.exists():
                try:
                    if _is_safe_url(url):
                        resp = http_session.get(url, timeout=3)
                        if resp.status_code == 200:
                            cov_path.write_bytes(resp.content)
                except Exception:
                    pass
            
            if cov_path.exists():
                try:
                    img_b64 = base64.b64encode(cov_path.read_bytes()).decode("ascii")
                    data_uri = f"data:image/jpeg;base64,{img_b64}"
                    _cache_set_data_uri(cache_key, data_uri)
                    return (data_uri, name, src_val)
                except Exception:
                    return (url, name, src_val)
            return (url, name, src_val)

        gallery = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(results_list))) as executor:
            gallery = list(executor.map(fetch_one, results_list))

        cards_html: list[str] = []
        try: fav_set = get_favorites_db().get_all()
        except Exception: fav_set = set()

        for idx, (img_src, name, source) in enumerate(gallery):
            char_id = results_list[idx].get("id")
            badges_html = _render_card_badges(
                results_list[idx],
                is_favorite=bool(char_id and int(char_id) in fav_set),
            )
            
            safe_img = html.escape(str(img_src or ""), quote=True)
            safe_name = html.escape(str(name or ""))
            global_idx = global_offset + idx
            onclick_js = (
                "const app=(window.gradioApp?window.gradioApp():document);"
                f"const input=app.querySelector('#{target_idx_elem_id} textarea, #{target_idx_elem_id} input');"
                "if(!input){return false;}"
                f"input.value='{global_idx}';"
                "input.dispatchEvent(new Event('input',{bubbles:true}));"
                "input.dispatchEvent(new Event('change',{bubbles:true}));"
                "return false;"
            )
            safe_onclick = html.escape(onclick_js, quote=True)
            cards_html.append(
                f"""
                <div class='civmodelcard' role='button' tabindex='0' onclick="{safe_onclick}" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();this.click();}}">
                    <figure>
                        {badges_html}
                        <img src='{safe_img}' alt='{safe_name}' loading='lazy' />
                        <figcaption>{safe_name}</figcaption>
                    </figure>
                </div>
                """
            )

        return (
            f"<div id='{target_idx_elem_id}_html' class='sdcf-char-gallery' style='--sdcf-gallery-cols:{gallery_columns};--sdcf-mobile-cols:{mobile_columns};--sdcf-thumb-size:{thumb_size}px'><div class='civmodellist'>"
            + "".join(cards_html)
            + "</div></div>"
        )

    def _build_preview_html(src: str | None, title: str, is_favorite: bool = False, source: str = "danbooru") -> str:
        if not src:
            return "<div class='sdcf-preview-empty'>No preview</div>"

        safe_src = html.escape(src, quote=True)
        safe_title = html.escape(title or "Preview")
        source_value = (source or "danbooru").strip().lower()
        if source_value not in {"danbooru", "e621", "anima"}:
            source_value = "danbooru"
        safe_source = html.escape(source_value)
        fav_preview_badge = "<div class='sdcf-badge sdcf-badge-favorite sdcf-preview-favorite'>favorite</div>" if is_favorite else ""
        src_preview_badge = f"<div class='sdcf-badge sdcf-badge-{safe_source} sdcf-preview-source'>{safe_source}</div>"
        return f"""
<div class='sdcf-preview-wrap'>
    {fav_preview_badge}
    {src_preview_badge}
    <div class='sdcf-preview-hint'>Click to expand</div>
    <img
        src='{safe_src}'
        alt='{safe_title}'
        class='sdcf-preview-image'
        onclick="const m=document.getElementById('sdcf-preview-modal');const i=document.getElementById('sdcf-preview-modal-img');if(m&&i){{i.src=this.src;m.style.display='flex';}}"
    />
<div id='sdcf-preview-modal' class='sdcf-preview-modal' onclick="if(event.target===this){{this.style.display='none';}}">
    <button class='sdcf-preview-close' onclick="document.getElementById('sdcf-preview-modal').style.display='none';return false;">✕</button>
    <img id='sdcf-preview-modal-img' alt='Expanded preview' class='sdcf-preview-modal-img' />
</div>
</div>
"""

    def _favorite_button_label(char_id) -> str:
        try:
            if char_id and get_favorites_db().is_favorite(int(char_id)):
                return "💔 Unfavorite"
        except Exception:
            pass
        return "🤍 Favorite"

    def _prompt_update(value: str, representation: dict | None = None):
        label = "Prompt tags"
        if representation and representation.get("prompt_override_conflict"):
            label = "Prompt tags — local override needs review"
        elif representation and representation.get("prompt_overridden"):
            label = "Prompt tags — local override"
        return gr.update(value=value, label=label)

    def _select_by_index(results_state, row_idx):
        if not results_state or row_idx < 0 or row_idx >= len(results_state):
            return (
                "<div class='sdcf-preview-empty'>No preview</div>",
                "",
                "",
                "",
                _prompt_update(""),
                None,
                "",
                "🤍 Favorite",
                gr.update(choices=[], value=None, visible=False),
                {},
            )
        char = dict(results_state[row_idx])
        char_id = char.get("id")
        if char_id:
            fresh_representations = cdb.get_representations(int(char_id))
            if fresh_representations:
                selected_representation = next(
                    (
                        item
                        for item in fresh_representations
                        if item.get("source") == char.get("source")
                    ),
                    fresh_representations[0],
                )
                char["representations"] = fresh_representations
                char.update(
                    {
                        "source": selected_representation["source"],
                        "representation_id": selected_representation[
                            "representation_id"
                        ],
                        "source_record_id": selected_representation[
                            "source_record_id"
                        ],
                        "tags": selected_representation["prompt_raw"],
                        "source_prompt_raw": selected_representation[
                            "source_prompt_raw"
                        ],
                        "image_url": selected_representation["image_url"],
                        "rank": selected_representation["rank"],
                        "danbooru_tag": selected_representation["canonical_tag"],
                        "prompt_overridden": selected_representation[
                            "prompt_overridden"
                        ],
                        "prompt_override_conflict": selected_representation[
                            "prompt_override_conflict"
                        ],
                    }
                )
        canonical_tag = (char.get("danbooru_tag") or "").strip()
        # DB tags are mandatory — always use them as the prompt base.
        # canonical_tag is only a fallback when tags is empty.
        prompt_value = (char.get("tags") or canonical_tag or "").strip()
        
        img_url = char.get("image_url")
        representation_id = char.get("representation_id")
        image_value = None
        if img_url:
            image_value = img_url
            if representation_id or char_id:
                try:
                    import base64
                    repo_root = Path(__file__).resolve().parent.parent
                    covers_dir = repo_root / "data" / "covers"
                    cache_key = str(
                        representation_id or f"{char_id}:{char.get('source', 'danbooru')}"
                    ).replace(":", "_")
                    cov_path = covers_dir / f"v2_{cache_key}.jpg"
                    if cov_path.exists():
                        image_value = f"data:image/jpeg;base64,{base64.b64encode(cov_path.read_bytes()).decode('ascii')}"
                except Exception:
                    pass

        is_favorite = False
        try:
            if char_id:
                is_favorite = get_favorites_db().is_favorite(int(char_id))
        except Exception:
            is_favorite = False

        preview_html = _build_preview_html(
            image_value,
            char.get("name") or "Preview",
            is_favorite=is_favorite,
            source=char.get("source", "danbooru"),
        )
        representations = char.get("representations") or []
        active_representation = next(
            (
                item
                for item in representations
                if item.get("source") == char.get("source")
            ),
            None,
        )
        representation_choices = [
            str(item.get("source"))
            for item in representations
            if item.get("source")
        ]

        return (
            preview_html,
            char["name"],
            char.get("series") or "",
            canonical_tag,
            _prompt_update(prompt_value, active_representation),
            char.get("id"),
            _normalize_wildcard_name(char["name"]),
            _favorite_button_label(char.get("id")),
            gr.update(
                choices=representation_choices,
                value=char.get("source"),
                visible=len(representation_choices) > 1,
            ),
            char,
        )

    def _change_representation(source, selected_char):
        if not selected_char or not source:
            return (
                gr.update(),
                gr.update(),
                gr.update(),
                selected_char or {},
            )
        representation = next(
            (
                item
                for item in selected_char.get("representations", [])
                if item.get("source") == source
            ),
            None,
        )
        if representation is None:
            return gr.update(), gr.update(), gr.update(), selected_char

        updated = dict(selected_char)
        updated.update(
            {
                "source": representation["source"],
                "representation_id": representation["representation_id"],
                "source_record_id": representation["source_record_id"],
                "tags": representation["prompt_raw"],
                "source_prompt_raw": representation["source_prompt_raw"],
                "image_url": representation["image_url"],
                "rank": representation["rank"],
                "danbooru_tag": representation["canonical_tag"],
                "prompt_overridden": representation["prompt_overridden"],
                "prompt_override_conflict": representation[
                    "prompt_override_conflict"
                ],
            }
        )
        preview_html = _build_preview_html(
            representation.get("image_url"),
            updated.get("name") or "Preview",
            is_favorite=get_favorites_db().is_favorite(int(updated["id"])),
            source=representation["source"],
        )
        return (
            gr.update(value=preview_html),
            gr.update(value=representation["canonical_tag"]),
            _prompt_update(representation["prompt_raw"], representation),
            updated,
        )

    # --- Recently viewed helpers ---

    def _save_recent_history(recents, do_save):
        if not do_save:
            return
        try:
            import json
            recent_file = Path(__file__).resolve().parent.parent / "data" / "recent_viewed.json"
            recent_file.parent.mkdir(parents=True, exist_ok=True)
            recent_file.write_text(json.dumps(recents), "utf-8")
        except Exception:
            pass

    def _push_recent(char: dict, current_recents: list, do_save: bool = True) -> list:
        """Prepend char to recent list, deduplicate by id, keep last 100."""
        char_id = char.get("id")
        updated = [c for c in current_recents if c.get("id") != char_id]
        updated.insert(0, {
            "id": char_id,
            "name": char.get("name", ""),
            "series": char.get("series") or "",
            "tags": char.get("tags") or "",
            "danbooru_tag": char.get("danbooru_tag") or "",
            "image_url": char.get("image_url") or "",
            "source": char.get("source", "danbooru"),
            "sources": char.get("sources") or [char.get("source", "danbooru")],
            "source_combination": char.get("source_combination")
            or char.get("source", "danbooru"),
            "representation_id": char.get("representation_id"),
            "source_record_id": char.get("source_record_id"),
            "representations": char.get("representations") or [],
            "exclusive_source": char.get("exclusive_source"),
            "exclusivity_status": char.get("exclusivity_status"),
            "is_variation": bool(char.get("is_variation")),
        })
        final_list = updated[:100]
        _save_recent_history(final_list, do_save)
        return final_list

    def on_row_select(results_state, recent_chars, do_save, recent_page, evt: gr.SelectData):
        row_idx = evt.index[0] if isinstance(evt.index, (list, tuple)) else evt.index
        card_outputs = _select_by_index(results_state, row_idx)
        if results_state and 0 <= row_idx < len(results_state):
            updated_recents = _push_recent(results_state[row_idx], recent_chars, do_save)
        else:
            updated_recents = recent_chars
        
        t, g, i, p = _render_recent_page(updated_recents, recent_page)
        return (*card_outputs, updated_recents, t, g, p, gr.update(value=i))

    def on_gallery_click(idx_text, results_state, recent_chars, do_save, recent_page):
        try:
            row_idx = int(float(idx_text))
        except Exception:
            row_idx = -1
        card_outputs = _select_by_index(results_state, row_idx)
        if results_state and 0 <= row_idx < len(results_state):
            updated_recents = _push_recent(results_state[row_idx], recent_chars, do_save)
        else:
            updated_recents = recent_chars
        
        t, g, i, p = _render_recent_page(updated_recents, recent_page)
        return (*card_outputs, updated_recents, t, g, p, gr.update(value=i))

    def on_recent_row_select(recent_chars, do_save, recent_page, evt: gr.SelectData):
        row_idx = evt.index[0] if isinstance(evt.index, (list, tuple)) else evt.index
        limit = get_shared_opt("sdcf_search_limit", 30)
        try: limit = int(limit)
        except Exception: limit = 30
        limit = max(1, min(limit, 30))
        offset = (max(1, recent_page) - 1) * limit
        actual_idx = offset + row_idx

        card_outputs = _select_by_index(recent_chars, actual_idx)
        if recent_chars and 0 <= actual_idx < len(recent_chars):
            updated_recents = _push_recent(recent_chars[actual_idx], recent_chars, do_save)
        else:
            updated_recents = recent_chars

        t, g, i, p = _render_recent_page(updated_recents, recent_page)
        return (*card_outputs, updated_recents, t, g, p, gr.update(value=i))

    def on_recent_click(idx_text, recent_chars, do_save, recent_page):
        """Select a character from the recently viewed panel."""
        try:
            row_idx = int(float(idx_text))
        except Exception:
            row_idx = -1
        card_outputs = _select_by_index(recent_chars, row_idx)
        # Re-push to front when re-selected
        if recent_chars and 0 <= row_idx < len(recent_chars):
            updated_recents = _push_recent(recent_chars[row_idx], recent_chars, do_save)
        else:
            updated_recents = recent_chars
            
        t, g, i, p = _render_recent_page(updated_recents, recent_page)
        return (*card_outputs, updated_recents, t, g, p, gr.update(value=i))


    def _refresh_selected_state_from_db(selected_state):
        updated_state = dict(selected_state or {})
        selected_id = updated_state.get("id")
        selected_source = updated_state.get("source")
        if not selected_id or not selected_source:
            return updated_state, None
        representations = cdb.get_representations(int(selected_id))
        selected_representation = next(
            (
                item
                for item in representations
                if item.get("source") == selected_source
            ),
            None,
        )
        if selected_representation is None:
            return updated_state, None
        updated_state["representations"] = representations
        updated_state.update(
            {
                "representation_id": selected_representation["representation_id"],
                "source_record_id": selected_representation["source_record_id"],
                "tags": selected_representation["prompt_raw"],
                "source_prompt_raw": selected_representation[
                    "source_prompt_raw"
                ],
                "image_url": selected_representation["image_url"],
                "rank": selected_representation["rank"],
                "danbooru_tag": selected_representation["canonical_tag"],
                "prompt_overridden": selected_representation["prompt_overridden"],
                "prompt_override_conflict": selected_representation[
                    "prompt_override_conflict"
                ],
            }
        )
        return updated_state, selected_representation

    def save_manual_danbooru_tag(selected_id, manual_tag, selected_state):
        if not selected_id:
            return (
                gr.update(value="⚠️ Select a character first"),
                gr.update(),
                selected_state or {},
            )
        manual_tag = (manual_tag or "").strip()
        if not manual_tag:
            return (
                gr.update(value="⚠️ Enter a Danbooru tag first"),
                gr.update(),
                selected_state or {},
            )
        if (selected_state or {}).get("source") != "danbooru":
            return (
                gr.update(
                    value=(
                        "⚠️ Switch to the Danbooru representation before saving "
                        "a lookup tag"
                    )
                ),
                gr.update(),
                selected_state or {},
            )
        ok = cdb.save_danbooru_tag(int(selected_id), manual_tag)
        if not ok:
            return (
                gr.update(value="❌ Failed to save Danbooru tag"),
                gr.update(),
                selected_state or {},
            )
        updated_state, _ = _refresh_selected_state_from_db(selected_state)
        return (
            gr.update(value="✅ Danbooru lookup tag saved; source prompt unchanged"),
            gr.update(),
            updated_state,
        )

    def save_prompt_override(selected_id, prompt, selected_state):
        if not selected_id:
            return (
                gr.update(value="⚠️ Select a character first"),
                gr.update(),
                selected_state or {},
            )
        selected_source = str((selected_state or {}).get("source") or "").strip()
        if not selected_source:
            return (
                gr.update(value="⚠️ Select a source representation first"),
                gr.update(),
                selected_state or {},
            )
        prompt = (prompt or "").strip()
        if not prompt:
            return (
                gr.update(value="⚠️ Prompt cannot be empty"),
                gr.update(),
                selected_state or {},
            )
        if not cdb.save_prompt_override(
            int(selected_id),
            selected_source,
            prompt,
        ):
            return (
                gr.update(value="❌ Failed to save prompt override"),
                gr.update(),
                selected_state or {},
            )
        updated_state, representation = _refresh_selected_state_from_db(
            selected_state
        )
        effective_prompt = (
            representation["prompt_raw"] if representation is not None else prompt
        )
        return (
            gr.update(
                value=(
                    f"✅ {selected_source} prompt override saved locally; "
                    "source catalogue unchanged"
                )
            ),
            _prompt_update(effective_prompt, representation),
            updated_state,
        )

    def reset_prompt_override(selected_id, selected_state):
        if not selected_id:
            return (
                gr.update(value="⚠️ Select a character first"),
                gr.update(),
                selected_state or {},
            )
        selected_source = str((selected_state or {}).get("source") or "").strip()
        if not selected_source:
            return (
                gr.update(value="⚠️ Select a source representation first"),
                gr.update(),
                selected_state or {},
            )
        if not cdb.reset_prompt_override(int(selected_id), selected_source):
            return (
                gr.update(value="❌ Failed to reset prompt override"),
                gr.update(),
                selected_state or {},
            )
        updated_state, representation = _refresh_selected_state_from_db(
            selected_state
        )
        source_prompt = (
            representation["prompt_raw"] if representation is not None else ""
        )
        return (
            gr.update(value=f"✅ Restored the packaged {selected_source} prompt"),
            _prompt_update(source_prompt, representation),
            updated_state,
        )

    def _normalize_wildcard_name(name: str) -> str:
        name = (name or "").strip().replace(" ", "_").lower()
        name = re.sub(r"[^a-z0-9_\-]", "", name)
        return name[:50]

    def _order_tags_novelai_like(tags: list[str], category_map: dict[str, int]) -> list[str]:
        # Inspired by Takenoko's ordering concept, implemented from scratch.
        count_re = re.compile(r"^[1-6]\+?(girl|boy)s?$", re.IGNORECASE)
        boys: list[str] = []
        girls: list[str] = []
        characters: list[str] = []
        series: list[str] = []
        others: list[str] = []

        for tag in tags:
            t = (tag or "").strip()
            if not t:
                continue
            lower_t = t.lower().replace("_", " ")
            if count_re.match(lower_t):
                if "girl" in lower_t:
                    girls.append(t)
                else:
                    boys.append(t)
                continue

            cat = category_map.get(lower_t)
            if cat == 4:
                characters.append(t)
            elif cat == 3:
                series.append(t)
            else:
                others.append(t)

        return boys + girls + characters + series + others

    def do_add_to_generate(tags, deduplicate_enabled):
        if not tags:
            return gr.update(value="⚠️ No tags to add")
        if deduplicate_enabled:
            return gr.update(value=f"✅ Added to {layout.target()} (dedupe on)")
        return gr.update(value=f"✅ Added to {layout.target()}")

    def do_export_wildcard_txt(name: str, tags: str, target_dir: str, dir_map: dict[str, str]):
        safe = _normalize_wildcard_name(name)
        if not safe:
            return gr.update(value="⚠️ Enter a valid wildcard name")
        if not tags or not tags.strip():
            return gr.update(value="⚠️ No tags to export")
        if not target_dir:
            return gr.update(value="⚠️ Select a target wildcards folder")
        try:
            selected = (dir_map or {}).get(target_dir, "")
            if not selected:
                return gr.update(value="❌ Invalid target folder")
            target_path = Path(selected).resolve()
            target_path.mkdir(parents=True, exist_ok=True)
            out_file = target_path / f"{safe}.txt"
            out_file.write_text(tags.strip() + "\n", encoding="utf-8")
            out_str = str(out_file).replace("\\", "/")
            return gr.update(value=f"✅ Saved {out_str} — use __{safe}__ in prompt")
        except Exception as exc:
            return gr.update(value=f"❌ Failed to save wildcard: {exc}")

    def do_send_to_generate(tags):
        if not tags:
            return gr.update(value="⚠️ No tags to send")
        return gr.update(value=f"✅ Sent to {layout.target()}")

    def do_copy_tags(tags):
        if not tags:
            return gr.update(value="⚠️ No tags to copy")
        return gr.update(value="✅ Copied to clipboard")

    btn_char_search.click(
        search_first_page,
        inputs=[char_search, char_series, tag_status_filter, source_filter, exclusive_filter, favorites_only, recent_chars_state, recent_page_state],
        outputs=[char_results, char_gallery, char_results_state, current_page_state, total_pages_state, page_jump_bot, page_indicator_bot, recent_searches, char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
        **get_js_kw("""(query, series, tag_status, source, exclusive, favorites_only, recent_chars, recent_page) => {
            const normalized = (value) => (value || '').toLowerCase().replace(/\\s+/g, '');
            const targetKey = normalized('search results');
            const app = (window.gradioApp ? window.gradioApp() : document);
            const candidates = app.querySelectorAll('button, [role="tab"]');
            for (const candidate of candidates) {
                const text = normalized(candidate.textContent);
                const id = normalized(candidate.id || '');
                const controls = normalized(candidate.getAttribute('aria-controls') || '');
                if (text === targetKey || id.includes('tab_search') || controls.includes('tab_search')) {
                    candidate.click();
                    break;
                }
            }
            setTimeout(() => {
                const results = app.querySelector('#sdcf_char_results');
                const viewport = results && results.querySelector(
                    '.ag-body-viewport, .svelte-virtual-list-viewport, [data-testid="dataframe"]'
                );
                if (viewport) viewport.scrollTop = 0;
            }, 0);
            return [query, series, tag_status, source, exclusive, favorites_only, recent_chars, recent_page];
        }""")
    )
    recent_searches.change(
        load_recent_search,
        inputs=[recent_searches, char_series, tag_status_filter, source_filter, exclusive_filter, favorites_only, recent_chars_state, recent_page_state],
        outputs=[char_search, char_results, char_gallery, char_results_state, current_page_state, total_pages_state, page_jump_bot, page_indicator_bot, recent_searches, char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    char_search.submit(
        search_first_page,
        inputs=[char_search, char_series, tag_status_filter, source_filter, exclusive_filter, favorites_only, recent_chars_state, recent_page_state],
        outputs=[char_results, char_gallery, char_results_state, current_page_state, total_pages_state, page_jump_bot, page_indicator_bot, recent_searches, char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
        **get_js_kw("""(query, series, tag_status, source, exclusive, favorites_only, recent_chars, recent_page) => {
            const app = (window.gradioApp ? window.gradioApp() : document);
            const results = app.querySelector('#sdcf_char_results');
            const viewport = results && results.querySelector(
                '.ag-body-viewport, .svelte-virtual-list-viewport, [data-testid="dataframe"]'
            );
            if (viewport) viewport.scrollTop = 0;
            return [query, series, tag_status, source, exclusive, favorites_only, recent_chars, recent_page];
        }"""),
    )
    
    
    btn_prev_page_bot.click(
        prev_page_action,
        inputs=[char_search, char_series, tag_status_filter, source_filter, exclusive_filter, favorites_only, current_page_state, recent_chars_state, recent_page_state],
        outputs=[char_results, char_gallery, char_results_state, current_page_state, total_pages_state, page_jump_bot, page_indicator_bot, recent_searches, char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    btn_next_page_bot.click(
        next_page_action,
        inputs=[char_search, char_series, tag_status_filter, source_filter, exclusive_filter, favorites_only, current_page_state, total_pages_state, recent_chars_state, recent_page_state],
        outputs=[char_results, char_gallery, char_results_state, current_page_state, total_pages_state, page_jump_bot, page_indicator_bot, recent_searches, char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    
    page_jump_bot.submit(
        jump_page_action,
        inputs=[char_search, char_series, tag_status_filter, source_filter, exclusive_filter, favorites_only, page_jump_bot, total_pages_state, recent_chars_state, recent_page_state],
        outputs=[char_results, char_gallery, char_results_state, current_page_state, total_pages_state, page_jump_bot, page_indicator_bot, recent_searches, char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    btn_char_clear_search.click(
        do_clear_search,
        outputs=[char_search, char_series, tag_status_filter, source_filter, exclusive_filter, favorites_only, recent_searches],
    )
    # New rows (a search, another page, the recent or favorite list changing): the list scrolls back to its first row.
    # Gradio 4's table scrolls itself and keeps where it was, so a short list after a long one showed its end
    _list_to_top_js = """() => {
        setTimeout(() => {
            const app = (window.gradioApp ? window.gradioApp() : document);
            app.querySelectorAll('.sdcf-list-df table').forEach((t) => { t.scrollTop = 0; });
        }, 50);
    }"""
    for _list_df in (char_results, recent_results_df, fav_results_df):
        _list_df.change(None, None, None, **get_js_kw(_list_to_top_js))

    char_results.select(
        on_row_select,
        inputs=[char_results_state, recent_chars_state, recent_save_session, recent_page_state],
        outputs=[char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    gallery_click_idx.change(
        on_gallery_click,
        inputs=[gallery_click_idx, char_results_state, recent_chars_state, recent_save_session, recent_page_state],
        outputs=[char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    recent_select_idx.change(
        on_recent_click,
        inputs=[recent_select_idx, recent_chars_state, recent_save_session, recent_page_state],
        outputs=[char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    recent_results_df.select(
        on_recent_row_select,
        inputs=[recent_chars_state, recent_save_session, recent_page_state],
        outputs=[char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    representation_source.change(
        _change_representation,
        inputs=[representation_source, char_selected_state],
        outputs=[
            char_image,
            char_danbooru_tag_out,
            char_tags_out,
            char_selected_state,
        ],
    )

    def clear_recent_viewed():
        empty = []
        try:
            recent_file = Path(__file__).resolve().parent.parent / "data" / "recent_viewed.json"
            if recent_file.exists():
                recent_file.unlink()
        except:
            pass
        t, g, i, p = _render_recent_page(empty, 1)
        return empty, t, g, p, gr.update(value=i)

    btn_clear_recent.click(
        clear_recent_viewed,
        outputs=[recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent]
    )

    def prev_recent_action(recent_chars, page):
        new_page = max(1, page - 1)
        t, g, i, p = _render_recent_page(recent_chars, new_page)
        return t, g, p, gr.update(value=i)

    def next_recent_action(recent_chars, page):
        new_page = page + 1
        t, g, i, p = _render_recent_page(recent_chars, new_page)
        return t, g, p, gr.update(value=i)

    btn_prev_recent.click(
        prev_recent_action,
        inputs=[recent_chars_state, recent_page_state],
        outputs=[recent_results_df, recent_html, recent_page_state, page_indicator_recent]
    )

    btn_next_recent.click(
        next_recent_action,
        inputs=[recent_chars_state, recent_page_state],
        outputs=[recent_results_df, recent_html, recent_page_state, page_indicator_recent]
    )

    def do_refresh_favs():
        fav_ids: list[int] = []
        fav_file = Path(__file__).resolve().parent.parent / "data" / "favorites.json"
        try:
            if fav_file.exists():
                import json
                raw = json.loads(fav_file.read_text("utf-8"))
                if isinstance(raw, list):
                    fav_ids = [int(v) for v in raw if str(v).isdigit()]
        except Exception:
            fav_ids = []

        # Fallback to in-memory helper in case file read fails unexpectedly.
        if not fav_ids:
            try:
                from wildcard_creator.favorites import get_favorites_db
                fav_ids = sorted(get_favorites_db().get_all())
            except Exception:
                fav_ids = []

        if not fav_ids:
            empty = []
            return empty, _render_list_df(empty), _render_gallery_html(empty, "sdcf_fav_select_idx")

        # Load the favorite characters from DB using search with favorites_list filter
        fav_list, _ = cdb.search("", favorites_list=fav_ids, limit=len(fav_ids))
        return fav_list, _render_list_df(fav_list), _render_gallery_html(fav_list, "sdcf_fav_select_idx")

    btn_refresh_favs.click(
        do_refresh_favs,
        outputs=[fav_chars_state, fav_results_df, fav_html]
    )

    fav_results_df.select(
        on_row_select,
        inputs=[fav_chars_state, recent_chars_state, recent_save_session, recent_page_state],
        outputs=[char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )
    fav_select_idx.change(
        on_gallery_click,
        inputs=[fav_select_idx, fav_chars_state, recent_chars_state, recent_save_session, recent_page_state],
        outputs=[char_image, char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out, char_selected_id, wildcard_name, btn_favorite_toggle, representation_source, char_selected_state, recent_chars_state, recent_results_df, recent_html, recent_page_state, page_indicator_recent],
    )

    btn_char_save_tag.click(
        save_manual_danbooru_tag,
        inputs=[char_selected_id, char_danbooru_tag_out, char_selected_state],
        outputs=[char_send_status, char_tags_out, char_selected_state],
        **get_js_kw("""(id, tag, selectedState) => {
            if(!confirm('Save this as your Danbooru lookup tag? The source prompt will not be changed.')) {
                throw new Error('Cancelled by user');
            }
            return [id, tag, selectedState];
        }""")
    )
    btn_char_save_prompt.click(
        save_prompt_override,
        inputs=[char_selected_id, char_tags_out, char_selected_state],
        outputs=[char_send_status, char_tags_out, char_selected_state],
        **get_js_kw("""(id, prompt, selectedState) => {
            const source = (selectedState && selectedState.source) || 'selected';
            if(!confirm(`Save this local prompt override for ${source}? The packaged source prompt will remain unchanged.`)) {
                throw new Error('Cancelled by user');
            }
            return [id, prompt, selectedState];
        }""")
    )
    btn_char_reset_prompt.click(
        reset_prompt_override,
        inputs=[char_selected_id, char_selected_state],
        outputs=[char_send_status, char_tags_out, char_selected_state],
        **get_js_kw("""(id, selectedState) => {
            const source = (selectedState && selectedState.source) || 'selected';
            if(!confirm(`Restore the packaged ${source} prompt and remove its local override?`)) {
                throw new Error('Cancelled by user');
            }
            return [id, selectedState];
        }""")
    )

    def _find_char_by_id_in_states(char_id, *states):
        for state in states:
            if not state:
                continue
            for item in state:
                try:
                    if int(item.get("id")) == int(char_id):
                        return item
                except Exception:
                    continue
        return None

    def toggle_favorite(
        char_id,
        selected_state,
        search_state,
        recent_state,
        fav_state,
    ):
        if not char_id:
            return gr.update(value="⚠️ Select a character first"), gr.update(), gr.update(), gr.update(), gr.update(), gr.update()
        try:
            from wildcard_creator.favorites import get_favorites_db
            db = get_favorites_db()
            is_fav = db.toggle(int(char_id))

            selected = (
                selected_state
                if selected_state and selected_state.get("id") == char_id
                else _find_char_by_id_in_states(
                    char_id,
                    search_state,
                    recent_state,
                    fav_state,
                )
            )
            preview_html = gr.update()
            if selected:
                preview_html = gr.update(
                    value=_build_preview_html(
                        selected.get("image_url"),
                        selected.get("name") or "Preview",
                        is_favorite=is_fav,
                        source=selected.get("source", "danbooru"),
                    )
                )

            updated_fav_state, updated_fav_df, updated_fav_html = do_refresh_favs()

            if is_fav:
                return (
                    gr.update(value="✅ Added to favorites"),
                    preview_html,
                    gr.update(value="💔 Unfavorite"),
                    updated_fav_state,
                    updated_fav_df,
                    updated_fav_html,
                )
            else:
                return (
                    gr.update(value="✅ Removed from favorites"),
                    preview_html,
                    gr.update(value="🤍 Favorite"),
                    updated_fav_state,
                    updated_fav_df,
                    updated_fav_html,
                )
        except Exception as e:
            return gr.update(value=f"❌ Failed to toggle favorite: {e}"), gr.update(), gr.update(), gr.update(), gr.update(), gr.update()

    btn_favorite_toggle.click(
        toggle_favorite,
        inputs=[
            char_selected_id,
            char_selected_state,
            char_results_state,
            recent_chars_state,
            fav_chars_state,
        ],
        outputs=[char_send_status, char_image, btn_favorite_toggle, fav_chars_state, fav_results_df, fav_html],
    )
    btn_char_send.click(
        fn=do_send_to_generate,
        inputs=[char_tags_out],
        outputs=[char_send_status],
        **get_js_kw("""(tags) => {
            const switchToTab = (target) => {
                const normalized = (value) => (value || '').toLowerCase().replace(/\\s+/g, '');
                const targetKey = normalized(target);
                const app = gradioApp();
                const candidates = app.querySelectorAll('button, [role="tab"]');
                for (const candidate of candidates) {
                    const text = normalized(candidate.textContent);
                    const id = normalized(candidate.id || '');
                    const controls = normalized(candidate.getAttribute('aria-controls') || '');
                    if (text === targetKey || id.includes(targetKey) || controls.includes(targetKey)) {
                        candidate.click();
                        return;
                    }
                }
            };
            const promptEl = (window.sdcfPromptField ? window.sdcfPromptField() : gradioApp().querySelector('#txt2img_prompt textarea'));
            if (promptEl && tags) {
                promptEl.value = tags;
                promptEl.dispatchEvent(new Event('input', {bubbles: true}));
                promptEl.dispatchEvent(new Event('change', {bubbles: true}));
                if (!(window.sdcfInExtraNetworks && window.sdcfInExtraNetworks())) switchToTab('txt2img');
            }
            return [tags];
        }""")
    )
    btn_char_add.click(
        fn=do_add_to_generate,
        inputs=[char_tags_out, add_deduplicate_state],
        outputs=[char_send_status],
        **get_js_kw("""(tags, deduplicateEnabled) => {
            const switchToTab = (target) => {
                const normalized = (value) => (value || '').toLowerCase().replace(/\\s+/g, '');
                const targetKey = normalized(target);
                const app = gradioApp();
                const candidates = app.querySelectorAll('button, [role="tab"]');
                for (const candidate of candidates) {
                    const text = normalized(candidate.textContent);
                    const id = normalized(candidate.id || '');
                    const controls = normalized(candidate.getAttribute('aria-controls') || '');
                    if (text === targetKey || id.includes(targetKey) || controls.includes(targetKey)) {
                        candidate.click();
                        return;
                    }
                }
            };
            const promptEl = (window.sdcfPromptField ? window.sdcfPromptField() : gradioApp().querySelector('#txt2img_prompt textarea'));
            if (!promptEl || !tags) return [tags];

            const dedupeOn = !(deduplicateEnabled === false || deduplicateEnabled === 'false' || deduplicateEnabled === 0 || deduplicateEnabled === '0');

            if (!dedupeOn) {
                const current = (promptEl.value || '').trim();
                promptEl.value = current ? `${current}, ${tags}` : tags;
                promptEl.dispatchEvent(new Event('input', {bubbles: true}));
                promptEl.dispatchEvent(new Event('change', {bubbles: true}));
                if (!(window.sdcfInExtraNetworks && window.sdcfInExtraNetworks())) switchToTab('txt2img');
                return [tags];
            }

            const parse = (s) => (s || '').split(',').map(x => x.trim()).filter(Boolean);
            const norm = (s) => (s || '').toLowerCase().replace(/_/g, ' ');
            const existing = parse(promptEl.value);
            const incoming = parse(tags);
            const seen = new Set(existing.map(norm));
            for (const tag of incoming) {
                const k = norm(tag);
                if (!seen.has(k)) {
                    existing.push(tag);
                    seen.add(k);
                }
            }

            promptEl.value = existing.join(', ');
            promptEl.dispatchEvent(new Event('input', {bubbles: true}));
            promptEl.dispatchEvent(new Event('change', {bubbles: true}));
            if (!(window.sdcfInExtraNetworks && window.sdcfInExtraNetworks())) switchToTab('txt2img');
            return [tags];
        }""")
    )
    btn_char_copy.click(
        fn=do_copy_tags,
        inputs=[char_tags_out],
        outputs=[char_send_status],
        **get_js_kw("""(tags) => {
            if (!tags) return [tags];
            if (navigator.clipboard && window.isSecureContext) {
                navigator.clipboard.writeText(tags);
            } else {
                const ta = document.createElement('textarea');
                ta.value = tags;
                ta.style.position = 'fixed';
                ta.style.opacity = '0';
                document.body.appendChild(ta);
                ta.focus();
                ta.select();
                document.execCommand('copy');
                document.body.removeChild(ta);
            }
            return [tags];
        }""")
    )
    btn_export_wildcard_txt.click(
        fn=do_export_wildcard_txt,
        inputs=[wildcard_name, char_tags_out, wildcard_target_dir, wildcard_dir_map_state],
        outputs=[char_send_status],
    )

    # =========================================================
    # Extra tags (discrete mode)

        
    _live_db = DanbooruDB()

    def _fetch_extra_tags(selected_name, selected_series, manual_danbooru_tag, current_prompt):
        def _empty():
            return (
                gr.update(choices=[], value=[], visible=False),
                gr.update(choices=[], value=[], visible=False),
                gr.update(choices=[], value=[], visible=False),
                gr.update(choices=[], value=[], visible=False),
                gr.update(choices=[], value=[], visible=False),
                {},
            )
            
        seed = (manual_danbooru_tag or selected_name or "").strip()
        if not seed:
            yield (*_empty(), gr.update(value="⚠️ Select a character first"))
            return

        yield (*_empty(), gr.update(value="⏳ Fetching live tags from Danbooru..."))

        login, api_key = _get_default_danbooru_auth()
        n_posts = get_shared_opt("sdcf_live_n_posts", 120)
        top_n = get_shared_opt("sdcf_live_top_n", 60)
        min_freq = get_shared_opt("sdcf_live_min_freq", 0.08)
        
        try:
            tags = _live_db.fetch_character_post_tags(
                seed, login=login, api_key=api_key, n_posts=n_posts, top_n=top_n, min_freq=min_freq
            )
        except Exception as exc:
            yield (*_empty(), gr.update(value=f"❌ {exc}"))
            return
            
        category_map: dict[str, int] = {}
        
        def _norm(tag_str):
            if not tag_str: return ""
            return tag_str.strip().lower().replace("_", " ")

        import re as re_mod
        existing_tags = set(re_mod.split(r",\s*", (current_prompt or "").strip().lower()))

        cat_lists = {4: [], 3: [], 0: [], 1: [], 5: []}
        
        for t in tags:
            try:
                name_val = t.name if hasattr(t, 'name') else t.get("tag", "") if isinstance(t, dict) else str(t)
                cat_val = t.category if hasattr(t, 'category') else t.get("category", 0) if isinstance(t, dict) else 0
            except:
                continue
                
            name_clean = _norm(name_val)
            if not name_clean or name_clean in existing_tags: continue
            
            cat_val = int(cat_val)
            if cat_val not in cat_lists: cat_val = 0
            
            cat_lists[cat_val].append(name_val)
            category_map[name_clean] = cat_val

        # Ensure seed and series
        seed_norm = _norm(seed)
        if seed and seed_norm not in category_map and seed_norm not in existing_tags:
            cat_lists[4].insert(0, seed)
            category_map[seed_norm] = 4
            
        series_norm = _norm(selected_series)
        if selected_series and series_norm not in category_map and series_norm not in existing_tags:
            cat_lists[3].insert(0, selected_series)
            category_map[series_norm] = 3

        def _dedup(items):
            seen = set()
            res = []
            for tag in items:
                k = _norm(tag)
                if k not in seen:
                    seen.add(k)
                    res.append(tag)
            return res
            
        c4 = _dedup(cat_lists[4])
        c3 = _dedup(cat_lists[3])
        c0 = _dedup(cat_lists[0])
        c1 = _dedup(cat_lists[1])
        c5 = _dedup(cat_lists[5])

        def _mk(lst):
            return gr.update(choices=lst, value=[], visible=len(lst) > 0)
            
        total = len(c4)+len(c3)+len(c0)+len(c1)+len(c5)

        yield (_mk(c4), _mk(c3), _mk(c0), _mk(c1), _mk(c5), category_map, gr.update(value=f"✅ Fetched {total} tags"))

    def _apply_extra_tags(current_prompt, c4, c3, c0, c1, c5, category_map):
        c4 = list(c4 or [])
        c3 = list(c3 or [])
        c0 = list(c0 or [])
        c1 = list(c1 or [])
        c5 = list(c5 or [])
        
        selected_extras = c4 + c3 + c0 + c1 + c5

        if not selected_extras:
            return gr.update(), gr.update(value="⚠️ Select at least one extra tag")

        current_parts = [p.strip() for p in (current_prompt or "").split(",") if p.strip()]

        def _norm(tag_str):
            return tag_str.strip().lower().replace("_", " ")

        seen = {_norm(p) for p in current_parts}
        added = []
        for tag in selected_extras:
            norm_tag = _norm(tag)
            if norm_tag not in seen:
                current_parts.append(tag)
                seen.add(norm_tag)
                added.append(tag)

        ordered = _order_tags_novelai_like(current_parts, category_map or {})

        if not added:
            return gr.update(value=", ".join(ordered)), gr.update(value="ℹ️ All selected tags were already present")

        return (
            gr.update(value=", ".join(ordered)),
            gr.update(value=f"✅ Added {len(added)} extra tag(s)"),
        )

    btn_char_reset.click(
        do_reset_search,
        outputs=[
            char_search,
            char_series,
            tag_status_filter,
            source_filter,
            exclusive_filter,
            favorites_only,
            char_results,
            char_gallery,
            char_results_state,
            current_page_state,
            total_pages_state,
            page_jump_bot,
            page_indicator_bot,
            recent_searches,
            char_image,
            char_name_out,
            char_series_out,
            char_danbooru_tag_out,
            char_tags_out,
            char_selected_id,
            btn_favorite_toggle,
            representation_source,
            char_selected_state,
            char_send_status,
            wildcard_name,
            extra_tag_character,
            extra_tag_copyright,
            extra_tag_general,
            extra_tag_artist,
            extra_tag_meta,
            extra_tags_meta,
        ],
    )

    btn_extra_fetch.click(
        _fetch_extra_tags,
        inputs=[char_name_out, char_series_out, char_danbooru_tag_out, char_tags_out],
        outputs=[
            extra_tag_character,
            extra_tag_copyright,
            extra_tag_general,
            extra_tag_artist,
            extra_tag_meta,
            extra_tags_meta,
            char_send_status
        ],
    )

    btn_extra_apply.click(
        _apply_extra_tags,
        inputs=[
            char_tags_out, 
            extra_tag_character,
            extra_tag_copyright,
            extra_tag_general,
            extra_tag_artist,
            extra_tag_meta,
            extra_tags_meta
        ],
        outputs=[char_tags_out, char_send_status],
    )

    gr.HTML('<button class="sdcf-jump-top" onclick="window.scrollTo({top: 0, behavior: \'smooth\'})" title="Jump to Top">⬆</button>')
    gr.HTML(
        """
<script>
(() => {
    const clickAutoFavoritesRefresh = () => {
        const app = (window.gradioApp ? window.gradioApp() : document);
        const btn = app.querySelector('#sdcf_fav_refresh_btn button, #sdcf_fav_refresh_btn');
        if (btn) {
            btn.click();
            return true;
        }
        return false;
    };

    let tries = 0;
    const maxTries = 20;
    const timer = setInterval(() => {
        tries += 1;
        if (clickAutoFavoritesRefresh() || tries >= maxTries) {
            clearInterval(timer);
        }
    }, 200);
})();
</script>
        """
    )

# ---------------------------------------------------------------------------

def build_ui() -> gr.Blocks:
    """
    Build the full Gradio UI (attach to SD WebUI via script_callbacks).
    Content renders directly inside Blocks — the WebUI wraps it in a tab via on_ui_tabs tuple.
    """
    import pathlib; csspath = pathlib.Path("style.css"); css_content = csspath.read_text(encoding="utf-8") if csspath.exists() else ""
    with gr.Blocks(analytics_enabled=False, elem_id="sdcf_main_blocks") as ui:
        if css_content:
            gr.HTML(f"<style>{css_content}</style>")
        _build_characters_content()
    return ui


def build_standalone_ui() -> gr.Blocks:
    """
    Build a standalone Gradio app for local development (no SD WebUI).
    Launch with: build_standalone_ui().launch(server_port=7861)
    """
    return build_ui()


# ---------------------------------------------------------------------------
# Dev launcher (python -m wildcard_creator.ui)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 7861
    app = build_standalone_ui()
    app.launch(server_port=port, server_name="127.0.0.1", share=False)
