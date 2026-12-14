"""
artist_tab.py — Artist Style References tab for SD Character Finder.

This module is self-contained: it builds the entire Artists tab UI,
handles search/gallery/preview/events, and injects tags into txt2img
via client-side JavaScript.

Usage (from ui.py):
    from wildcard_creator.artist_tab import build_artist_tab
    with gr.Tab("🎨 Artists", id="tab_artists"):
        artist_components = build_artist_tab()
"""

from __future__ import annotations

import base64
import concurrent.futures
import html
import logging
from collections import OrderedDict
from pathlib import Path

import gradio as gr
import requests

from wildcard_creator.artist_db import get_artist_db
from wildcard_creator import layout
from wildcard_creator.gradio_compat import list_height
from wildcard_creator.artist_favorites import get_artist_favorites_db

logger = logging.getLogger(__name__)


def _escape_tag_for_sd(tag: str) -> str:
    r"""Escape parentheses for Stable Diffusion prompt compatibility.
    
    In SD WebUI, parentheses are used for weight emphasis:
      (word)  -> increases weight
      \(word\) -> literal text
    
    Example: bb_(baalbuddy) -> bb_\(baalbuddy\)
    """
    return tag.replace("(", r"\(").replace(")", r"\)")

# ---------------------------------------------------------------------------
# Config / cache
# ---------------------------------------------------------------------------

COVER_CACHE_MAX = 500
http_session = requests.Session()
http_session.headers.update({"User-Agent": "SDCharacterFinder/1.0"})

_cover_data_uri_cache: OrderedDict[int, str] = OrderedDict()


def _cache_get(artist_id: int) -> str | None:
    val = _cover_data_uri_cache.get(artist_id)
    if val is not None:
        _cover_data_uri_cache.move_to_end(artist_id)
    return val


def _cache_set(artist_id: int, data_uri: str) -> None:
    _cover_data_uri_cache[artist_id] = data_uri
    _cover_data_uri_cache.move_to_end(artist_id)
    while len(_cover_data_uri_cache) > COVER_CACHE_MAX:
        _cover_data_uri_cache.popitem(last=False)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_settings_opt(key: str, default):
    try:
        from modules import shared
        if hasattr(shared, "opts") and hasattr(shared.opts, key):
            return getattr(shared.opts, key)
    except Exception:
        pass
    return default


def _is_safe_url(url: str) -> bool:
    """Validate URL against SSRF."""
    try:
        from urllib.parse import urlparse
        import socket

        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            return False
        hostname = parsed.hostname
        if not hostname:
            return False
        allowed = (
            ".donmai.us",
            ".e621.net",
            "e621.net",
            "downloadmost.com",
        )
        if not any(hostname == s or hostname.endswith(s) for s in allowed):
            return False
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
                    if ip.startswith("::1") or ip.startswith("fe80:") or ip.startswith("fc") or ip.startswith("fd"):
                        return False
        except Exception:
            pass
        return True
    except Exception:
        return False


def _download_cover(url: str, artist_id: int, preview_idx: int = 1) -> str | None:
    """Download cover, cache as base64 data URI, return the data URI or original URL.
    
    preview_idx: 1 for preview1 (Tifa style), 2 for preview2 (Harry style)
    """
    if not url or not artist_id:
        return None

    cache_key = (artist_id, preview_idx)
    cached = _cover_data_uri_cache.get(cache_key)
    if cached:
        _cover_data_uri_cache.move_to_end(cache_key)
        return cached

    repo_root = Path(__file__).resolve().parent.parent
    covers_dir = repo_root / "data" / "artist_covers"
    covers_dir.mkdir(parents=True, exist_ok=True)

    cov_path = covers_dir / f"{artist_id}_{preview_idx}.jpg"
    if not cov_path.exists():
        try:
            if _is_safe_url(url):
                resp = http_session.get(url, timeout=5)
                if resp.status_code == 200:
                    cov_path.write_bytes(resp.content)
        except Exception:
            pass

    if cov_path.exists():
        try:
            img_b64 = base64.b64encode(cov_path.read_bytes()).decode("ascii")
            data_uri = f"data:image/jpeg;base64,{img_b64}"
            _cover_data_uri_cache[cache_key] = data_uri
            _cover_data_uri_cache.move_to_end(cache_key)
            while len(_cover_data_uri_cache) > COVER_CACHE_MAX:
                _cover_data_uri_cache.popitem(last=False)
            return data_uri
        except Exception:
            return url
    return url


def _build_gallery_html(
    artists: list,
    fav_db,
    cols: int = 3,
    mobile_cols: int = 2,
    thumb_size: int = 260,
    target_idx_elem_id: str = "sdcf_artist_gallery_click_idx",
    hidden_click_btn_id: str = "sdcf_artist_hidden_click",
) -> str:
    """Render artist cards with dual preview images.

    target_idx_elem_id and hidden_click_btn_id allow the same gallery HTML to
    drive different Gradio inputs (e.g. search results vs favorites).
    """
    if not artists:
        return "<div class='sdcf-char-gallery sdcf-artist-gallery'><div class='civmodellist'><p style='padding:20px;text-align:center;color:var(--body-text-color-subdued)'>No artists found.</p></div></div>"

    def fetch_covers(artist):
        a_id = artist["id"]
        img1 = _download_cover(artist.get("image_url_1"), a_id, preview_idx=1)
        img2 = _download_cover(artist.get("image_url_2"), a_id, preview_idx=2)
        return (a_id, img1 or "", img2 or "")

    covers = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(artists))) as executor:
        for a_id, img1, img2 in executor.map(fetch_covers, artists):
            covers[a_id] = (img1, img2)

    cards_html = []
    for artist in artists:
        a_id = artist["id"]
        name = artist.get("display_name") or artist.get("name") or "Unknown"
        tag = artist.get("tag") or artist.get("name") or ""
        ref_count = artist.get("ref_count", 0)
        source = artist.get("source", "danbooru")
        img1, img2 = covers.get(a_id, ("", ""))

        safe_name = html.escape(name)
        safe_tag = html.escape(tag)
        safe_source = html.escape(source)
        safe_img1 = html.escape(img1, quote=True)
        safe_img2 = html.escape(img2, quote=True)

        is_fav = fav_db.is_favorite(a_id)
        fav_html = "<span class='sdcf-fav-badge'>❤️</span>" if is_fav else ""

        onclick_js = (
            "const app=(window.gradioApp?window.gradioApp():document);"
            f"const input=app.querySelector('#{target_idx_elem_id} textarea, #{target_idx_elem_id} input');"
            "if(input){"
            f"input.value='{a_id}';"
            "input.dispatchEvent(new Event('input',{bubbles:true}));"
            "input.dispatchEvent(new Event('change',{bubbles:true}));"
            "}"
            f"const btn=app.querySelector('#{hidden_click_btn_id}');"
            "if(btn){btn.click();}"
            "return false;"
        )
        safe_onclick = html.escape(onclick_js, quote=True)

        cards_html.append(
            f"""
            <div class='civmodelcard' role='button' tabindex='0' onclick="{safe_onclick}" onkeydown="if(event.key==='Enter'||event.key===' '){{event.preventDefault();this.click();}}">
                <figure>
                    {fav_html}
                    <div class='sdcf-ref-count'>{ref_count:,} refs</div>
                    <div class='sdcf-badge sdcf-badge-{safe_source}'>{safe_source}</div>
                    <img src='{safe_img1}' alt='{safe_name} - preview 1' loading='lazy' />
                    {f"<img src='{safe_img2}' alt='{safe_name} - preview 2' loading='lazy' />" if img2 else ""}
                    <figcaption>{safe_name}</figcaption>
                </figure>
            </div>
            """
        )

    wrapper_id = f"{target_idx_elem_id}_html"
    return (
        f"<div id='{wrapper_id}' class='sdcf-char-gallery sdcf-artist-gallery' style='--sdcf-artist-thumb-size:{thumb_size}px'><div class='civmodellist' style='grid-template-columns: repeat({cols}, minmax(0, 1fr));'>"
        + "".join(cards_html)
        + "</div></div>"
    )


def _build_preview_html(artist: dict | None, is_favorite: bool = False) -> str:
    """Build the side preview panel for a selected artist."""
    if not artist:
        return "<div class='sdcf-preview-empty'>No artist selected</div>"

    name = artist.get("display_name") or artist.get("name") or "Unknown"
    tag = artist.get("tag") or artist.get("name") or ""
    ref_count = artist.get("ref_count", 0)
    source = artist.get("source", "danbooru")
    a_id = artist.get("id", 0)

    img1 = _download_cover(artist.get("image_url_1"), a_id, preview_idx=1) or ""
    img2 = _download_cover(artist.get("image_url_2"), a_id, preview_idx=2) or ""

    safe_name = html.escape(name)
    safe_tag = html.escape(tag)
    safe_source = html.escape(source)
    safe_img1 = html.escape(img1, quote=True)
    safe_img2 = html.escape(img2, quote=True)

    fav_badge = "<div class='sdcf-badge sdcf-badge-favorite sdcf-preview-favorite'>favorite</div>" if is_favorite else ""
    src_badge = f"<div class='sdcf-badge sdcf-badge-{safe_source} sdcf-preview-source'>{safe_source}</div>"

    return f"""
<div class='sdcf-preview-wrap sdcf-artist-preview-wrap'>
    {fav_badge}
    {src_badge}
    <div class='sdcf-artist-preview-images'>
        <img src='{safe_img1}' alt='{safe_name} - style preview 1' />
        {f"<img src='{safe_img2}' alt='{safe_name} - style preview 2' />" if img2 else ""}
    </div>
    <div class='sdcf-artist-preview-info'>
        <div class='sdcf-artist-preview-name'>{safe_name}</div>
        <div class='sdcf-artist-preview-tag'>{safe_tag}</div>
        <div class='sdcf-artist-preview-refs'>{ref_count:,} reference images</div>
    </div>
</div>
"""


# ---------------------------------------------------------------------------
# Main builder
# ---------------------------------------------------------------------------

def build_artist_tab():
    """Build and return all Gradio components for the Artists tab."""

    def _get_artist_settings():
        """Read current settings for artists (called on each event to reflect changes)."""
        raw_limit = _get_settings_opt("sdcf_artist_search_limit", 24)
        raw_thumb_size = _get_settings_opt("sdcf_artist_gallery_thumb_size", 260)
        raw_gallery_columns = _get_settings_opt("sdcf_artist_gallery_columns", 3)
        return {
            "limit": max(6, min(int(raw_limit), 48)),
            "thumb_size": max(80, min(int(raw_thumb_size), 400)),
            "gallery_columns": max(1, min(int(raw_gallery_columns), 6)),
            "mobile_columns": max(1, min(int(raw_gallery_columns), 2)),
        }

    # -- States --
    artist_page_state = gr.State(1)
    artist_total_pages_state = gr.State(1)
    artist_results_state = gr.State([])
    artist_fav_state = gr.State([])
    artist_selected_id_state = gr.State(None)

    # Layout: the list | the artist card | the picture, as in the Characters tab (style.css, sdcf_layout.js)
    with gr.Row(elem_id="sdcf_artist_layout", elem_classes=["sdcf-layout"]):
        with gr.Column(min_width=0, elem_classes=["sdcf-col-list"]):
            # -- Search row --
            with gr.Row(elem_classes=["sdcf-searchbar"]):
                artist_search = gr.Textbox(
                    label="Search Artists",
                    show_label=False,
                    placeholder="Search artists: hammer, ebifurya...",
                    lines=1,
                    scale=4,
                    elem_id="sdcf_artist_search",
                )
                btn_artist_search = gr.Button("🔍 Search", variant="primary", scale=1, min_width=90)
            with gr.Accordion("Filters", open=False, elem_classes=["sdcf-filters"]):
                artist_source_filter = gr.Dropdown(
                    label="Source",
                    choices=["all", "danbooru", "e621", "anima"],
                    value="all",
                    elem_id="sdcf_artist_source",
                )
                btn_artist_clear = gr.Button("🗑️ Clear", size="sm")

            # -- Results area with Search + Favorites tabs --
            with gr.Tabs(elem_classes=["sdcf-result-tabs"]):
                with gr.Tab("🔍 Results", id="tab_artist_search"):
                    artist_gallery = gr.HTML(
                        value="<div id='sdcf_artist_gallery_html' class='sdcf-char-gallery sdcf-artist-gallery'><div class='civmodellist'></div></div>",
                        label="Artists",
                        elem_id="sdcf_artist_gallery_html",
                    )
                    artist_gallery_click_idx = gr.Textbox(value="-1", visible=False, elem_id="sdcf_artist_gallery_click_idx")
                    # Hidden button for reliable click event (Gradio 4 compatible)
                    btn_artist_hidden_click = gr.Button("Select Artist", visible=False, elem_id="sdcf_artist_hidden_click")

                    # -- Pagination --
                    with gr.Row(elem_classes=["sdcf-pager"]):
                        btn_artist_prev = gr.Button("◀", interactive=True, size="sm", min_width=40)
                        artist_page_jump = gr.Number(value=1, label="Page", precision=0, show_label=False, min_width=50)
                        artist_page_indicator = gr.Markdown("<div style='text-align: center; margin-top: 8px;'>Page 1 of 1</div>")
                        btn_artist_next = gr.Button("▶", interactive=True, size="sm", min_width=40)

                with gr.Tab("❤️ Favorites", id="tab_artist_favorites"):
                    btn_refresh_artist_favs = gr.Button("↻ Refresh Favorites", visible=True, elem_id="sdcf_artist_fav_refresh_btn", elem_classes=["sdcf-hidden-trigger"])
                    with gr.Tabs(elem_classes=["sdcf-view-tabs"]):
                        with gr.Tab("List", id="tab_artist_fav_list"):
                            artist_fav_results_df = gr.Dataframe(
                                headers=["name", "tag", "source", "rank"],
                                datatype=["str", "str", "str", "number"],
                                value=[],
                                show_label=False,
                                interactive=False,
                                wrap=False,
                                line_breaks=False,
                                **list_height(600),
                                row_count=(30, "fixed"),
                                elem_classes=["sdcf-list-df"],
                            )
                        with gr.Tab("Gallery", id="tab_artist_fav_gallery"):
                            artist_fav_html = gr.HTML(
                                value="<div id='sdcf_artist_fav_gallery_html' class='sdcf-char-gallery sdcf-artist-gallery'><div class='civmodellist'></div></div>",
                                elem_id="sdcf_artist_fav_gallery_html",
                            )
                    artist_fav_select_idx = gr.Textbox(value="-1", visible=False, elem_id="sdcf_artist_fav_select_idx")
                    btn_artist_fav_hidden_click = gr.Button("Select Favorite Artist", visible=False, elem_id="sdcf_artist_fav_hidden_click")

        # -- Artist detail panel --
        with gr.Column(min_width=0, elem_classes=["sdcf-col-card"]):
            with gr.Row(elem_classes=["sdcf-card-head"]):
                artist_name_out = gr.Textbox(
                    label="Artist",
                    show_label=False,
                    placeholder="Pick an artist from the list",
                    interactive=False,
                    lines=1,
                    scale=4,
                    elem_id="sdcf_artist_name",
                )
                btn_artist_favorite = gr.Button("🤍 Favorite", size="sm", scale=1, min_width=96)
            artist_tag_out = gr.Textbox(
                label="Tag for prompt",
                lines=1,
                interactive=True,
                elem_id="sdcf_artist_tag_out",
            )
            with gr.Row(elem_classes=["sdcf-actions"]):
                btn_artist_add = gr.Button(f"➕ Add to {layout.target()}", variant="primary", size="lg")
                btn_artist_copy = gr.Button("📋 Copy Tag", size="lg")
            artist_status = gr.Textbox(visible=True, interactive=False, show_label=False, label="Status",
                                       elem_classes=["sdcf-status"])

        with gr.Column(min_width=0, elem_classes=["sdcf-col-image"]):
            gr.HTML(
                "<div class='sdcf-mobile-nav'>"
                "<button type='button' class='sdcf-back'>← Results</button>"
                "<span class='sdcf-step'><button type='button' class='sdcf-prev' aria-label='Previous artist'>‹</button>"
                "<button type='button' class='sdcf-next' aria-label='Next artist'>›</button></span>"
                "</div>",
                elem_classes=["sdcf-mobile-nav-wrap"],
            )
            artist_preview = gr.HTML(
                value="<div class='sdcf-preview-empty'>No artist selected</div>",
                label="Preview",
                elem_id="sdcf_artist_preview",
            )

    # -----------------------------------------------------------------------
    # Event handlers
    # -----------------------------------------------------------------------

    def get_js_kw(js_code: str):
        """Return js= or _js= depending on Gradio version."""
        try:
            import gradio
            gv = tuple(int(x) for x in gradio.__version__.split(".")[:2])
            if gv >= (4, 0):
                return {"js": js_code}
        except Exception:
            pass
        return {"_js": js_code}

    def do_artist_search(query, source, page):
        db = get_artist_db()
        fav_db = get_artist_favorites_db()
        settings = _get_artist_settings()
        limit = settings["limit"]
        offset = (page - 1) * limit

        total = db.count(query=query, source=source)
        rows = db.search(query=query, source=source, limit=limit, offset=offset)
        results = [dict(r) for r in rows]
        total_pages = max(1, (total + limit - 1) // limit)

        gallery_html = _build_gallery_html(
            results,
            fav_db,
            cols=settings["gallery_columns"],
            mobile_cols=settings["mobile_columns"],
            thumb_size=settings["thumb_size"],
        )

        return [
            gr.update(value=gallery_html),
            results,
            page,
            total_pages,
            gr.update(value=f"<div style='text-align: center; margin-top: 8px;'>Page {page} of {total_pages}</div>"),
            page,
        ]

    def search_first_page(query, source):
        return do_artist_search(query, source, 1)

    def prev_page_action(query, source, page):
        new_page = max(1, page - 1)
        return do_artist_search(query, source, new_page)

    def next_page_action(query, source, page, total_pages):
        new_page = min(total_pages, page + 1)
        return do_artist_search(query, source, new_page)

    def jump_page_action(query, source, jump_page, total_pages):
        new_page = max(1, min(total_pages, int(jump_page or 1)))
        return do_artist_search(query, source, new_page)

    def on_artist_select(artist_id_str, results):
        artist_id = int(artist_id_str) if artist_id_str and artist_id_str != "-1" else None
        if not artist_id or not results:
            return [
                gr.update(value=""),
                gr.update(value=""),
                gr.update(value="<div class='sdcf-preview-empty'>No artist selected</div>"),
                gr.update(value="No artist selected"),
                None,
                gr.update(value="🤍 Favorite"),
            ]

        artist = None
        for r in results:
            if r.get("id") == artist_id:
                artist = r
                break

        if not artist:
            return [
                gr.update(value=""),
                gr.update(value=""),
                gr.update(value="<div class='sdcf-preview-empty'>No artist selected</div>"),
                gr.update(value="Artist not found"),
                None,
                gr.update(value="🤍 Favorite"),
            ]

        fav_db = get_artist_favorites_db()
        is_fav = fav_db.is_favorite(artist_id)
        preview_html = _build_preview_html(artist, is_favorite=is_fav)

        escaped_tag = _escape_tag_for_sd(artist.get("tag", "") or artist.get("name", ""))
        return [
            gr.update(value=artist.get("display_name", "") or artist.get("name", "")),
            gr.update(value=escaped_tag),
            gr.update(value=preview_html),
            gr.update(value=""),
            artist_id,
            gr.update(value="❤️ Unfavorite" if is_fav else "🤍 Favorite"),
        ]

    def _render_artist_list_df(results: list) -> list[list]:
        """Render artist results as a DataFrame-compatible list of rows."""
        rows = []
        for r in results:
            rows.append([
                r.get("display_name") or r.get("name") or "",
                r.get("tag") or r.get("name") or "",
                r.get("source", "danbooru"),
                r.get("rank", 0) or 0,
            ])
        return rows

    def toggle_artist_favorite(artist_id):
        if not artist_id:
            return gr.update(value="⚠️ No artist selected")
        fav_db = get_artist_favorites_db()
        is_fav = fav_db.toggle(artist_id)
        return gr.update(value="❤️ Unfavorite" if is_fav else "🤍 Favorite")

    def do_refresh_artist_favs():
        """Load all favorited artists from the DB and render list + gallery."""
        fav_db = get_artist_favorites_db()
        db = get_artist_db()
        fav_ids = sorted(fav_db.get_all())
        if not fav_ids:
            empty = []
            return empty, _render_artist_list_df(empty), _build_gallery_html(
                empty, fav_db, target_idx_elem_id="sdcf_artist_fav_select_idx", hidden_click_btn_id="sdcf_artist_fav_hidden_click"
            )

        rows = db.search(query="", source="all", limit=max(len(fav_ids), 1))
        # Filter to favorite IDs (search with favorites_list isn't in artist_db, do client-side)
        fav_results = [dict(r) for r in rows if r["id"] in fav_ids]
        return (
            fav_results,
            _render_artist_list_df(fav_results),
            _build_gallery_html(
                fav_results,
                fav_db,
                target_idx_elem_id="sdcf_artist_fav_select_idx",
                hidden_click_btn_id="sdcf_artist_fav_hidden_click",
            ),
        )

    def _find_artist_by_id(artist_id, *states):
        for state in states:
            if not state:
                continue
            for item in state:
                try:
                    if int(item.get("id")) == int(artist_id):
                        return item
                except Exception:
                    continue
        return None

    def on_artist_fav_select(artist_id_str, fav_state):
        """Select an artist from the favorites gallery."""
        return on_artist_select(artist_id_str, fav_state)

    def on_artist_fav_row_select(evt: gr.SelectData, fav_state):
        """Select an artist from the favorites DataFrame."""
        row_idx = evt.index[0] if isinstance(evt.index, (list, tuple)) else evt.index
        if not fav_state or row_idx < 0 or row_idx >= len(fav_state):
            return on_artist_select("-1", [])
        artist = fav_state[row_idx]
        return on_artist_select(str(artist.get("id", "-1")), fav_state)

    def do_artist_add(tag):
        if not tag:
            return gr.update(value="⚠️ No tag to add")
        return gr.update(value=f"✅ Added to {layout.target()}")

    def do_artist_copy(tag):
        if not tag:
            return gr.update(value="⚠️ No tag to copy")
        return gr.update(value="✅ Copied to clipboard")

    # -- Event wiring --

    btn_artist_search.click(
        fn=search_first_page,
        inputs=[artist_search, artist_source_filter],
        outputs=[artist_gallery, artist_results_state, artist_page_state, artist_total_pages_state, artist_page_indicator, artist_page_jump],
    )

    artist_search.submit(
        fn=search_first_page,
        inputs=[artist_search, artist_source_filter],
        outputs=[artist_gallery, artist_results_state, artist_page_state, artist_total_pages_state, artist_page_indicator, artist_page_jump],
    )

    btn_artist_clear.click(
        fn=lambda: ["", "all", 1],
        inputs=[],
        outputs=[artist_search, artist_source_filter, artist_page_state],
    )

    btn_artist_prev.click(
        fn=prev_page_action,
        inputs=[artist_search, artist_source_filter, artist_page_state],
        outputs=[artist_gallery, artist_results_state, artist_page_state, artist_total_pages_state, artist_page_indicator, artist_page_jump],
    )

    btn_artist_next.click(
        fn=next_page_action,
        inputs=[artist_search, artist_source_filter, artist_page_state, artist_total_pages_state],
        outputs=[artist_gallery, artist_results_state, artist_page_state, artist_total_pages_state, artist_page_indicator, artist_page_jump],
    )

    artist_page_jump.submit(
        fn=jump_page_action,
        inputs=[artist_search, artist_source_filter, artist_page_jump, artist_total_pages_state],
        outputs=[artist_gallery, artist_results_state, artist_page_state, artist_total_pages_state, artist_page_indicator, artist_page_jump],
    )

    artist_gallery_click_idx.change(
        fn=on_artist_select,
        inputs=[artist_gallery_click_idx, artist_results_state],
        outputs=[artist_name_out, artist_tag_out, artist_preview, artist_status, artist_selected_id_state, btn_artist_favorite],
    )
    
    # Hidden button click (fallback for Gradio 4 compatibility)
    btn_artist_hidden_click.click(
        fn=on_artist_select,
        inputs=[artist_gallery_click_idx, artist_results_state],
        outputs=[artist_name_out, artist_tag_out, artist_preview, artist_status, artist_selected_id_state, btn_artist_favorite],
    )

    btn_artist_favorite.click(
        fn=toggle_artist_favorite,
        inputs=[artist_selected_id_state],
        outputs=[btn_artist_favorite],
    )

    btn_refresh_artist_favs.click(
        fn=do_refresh_artist_favs,
        outputs=[artist_fav_state, artist_fav_results_df, artist_fav_html],
    )

    artist_fav_results_df.select(
        fn=on_artist_fav_row_select,
        inputs=[artist_fav_state],
        outputs=[artist_name_out, artist_tag_out, artist_preview, artist_status, artist_selected_id_state, btn_artist_favorite],
    )

    artist_fav_select_idx.change(
        fn=on_artist_fav_select,
        inputs=[artist_fav_select_idx, artist_fav_state],
        outputs=[artist_name_out, artist_tag_out, artist_preview, artist_status, artist_selected_id_state, btn_artist_favorite],
    )

    btn_artist_fav_hidden_click.click(
        fn=on_artist_fav_select,
        inputs=[artist_fav_select_idx, artist_fav_state],
        outputs=[artist_name_out, artist_tag_out, artist_preview, artist_status, artist_selected_id_state, btn_artist_favorite],
    )

    # Add to txt2img — injects tag into the prompt textarea via JS
    # Note: JS runs AFTER the Python fn. If JS returns a value it OVERWRITES the
    # Python output. We intentionally return undefined so Python's status msg wins.
    btn_artist_add.click(
        fn=do_artist_add,
        inputs=[artist_tag_out],
        outputs=[artist_status],
        **get_js_kw("""(tag) => {
            const promptEl = (window.sdcfPromptField ? window.sdcfPromptField() : gradioApp().querySelector('#txt2img_prompt textarea'));
            if (promptEl && tag) {
                const current = promptEl.value || '';
                const trimmed = current.trim();
                promptEl.value = trimmed ? (trimmed + ', ' + tag) : tag;
                promptEl.dispatchEvent(new Event('input', {bubbles: true}));
                promptEl.dispatchEvent(new Event('change', {bubbles: true}));
            }
        }""")
    )

    # Copy tag to clipboard
    btn_artist_copy.click(
        fn=do_artist_copy,
        inputs=[artist_tag_out],
        outputs=[artist_status],
        **get_js_kw("""(tag) => {
            if (tag) navigator.clipboard.writeText(tag).catch(() => {});
        }""")
    )

    # Return all components for external integration if needed
    return {
        "gallery": artist_gallery,
        "search": artist_search,
        "source_filter": artist_source_filter,
        "btn_search": btn_artist_search,
        "page_state": artist_page_state,
        "total_pages_state": artist_total_pages_state,
        "results_state": artist_results_state,
    }


def build_artist_ui():
    """Build and return a complete Gradio Blocks for the Artists tab (top-level)."""
    # Load CSS from style.css (same approach as ui.py)
    css_path = Path(__file__).resolve().parent.parent / "style.css"
    css_content = ""
    if css_path.exists():
        try:
            css_content = css_path.read_text(encoding="utf-8")
        except Exception:
            pass
    
    with gr.Blocks(elem_id="sdcf_main_blocks") as blocks:
        if css_content:
            gr.HTML(f"<style>{css_content}</style>")
        build_artist_tab()
    return blocks
