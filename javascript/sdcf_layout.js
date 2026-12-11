// SD Character Finder: where its UI is (Settings > SD Character Finder > Where the Character Finder is).
//
// "Extra Networks": the UI, built once in its own top-level tab (#sdcf_root), moves into the "Character Finder" tab of
// Extra Networks (an empty page, scripts/wildcard_creator.py) of txt2img or img2img, whichever is open, and the
// top-level tab's button is hidden. Send / Add write to the prompt of the tab the UI is in.
// "Own tab": nothing moves; Send / Add write to txt2img's prompt, as before.

(function () {
    const app = () => (window.gradioApp ? window.gradioApp() : document);

    // the generation tab the UI is in, in Extra Networks mode; txt2img otherwise
    function promptTab() {
        const root = app().querySelector("#sdcf_root");
        const pane = root && root.closest('[id$="_character_finder"]');
        return pane && pane.id.startsWith("img2img") ? "img2img" : "txt2img";
    }

    // the prompt Send / Add write to (used by the buttons' scripts in wildcard_creator/ui.py and artist_tab.py)
    window.sdcfPromptField = () => app().querySelector(`#${promptTab()}_prompt textarea`);
    // true when the UI sits in Extra Networks: the buttons then stay where they are instead of switching to txt2img
    window.sdcfInExtraNetworks = () => app().querySelector("#sdcf_layout")?.dataset.layout === "extra_networks";

    // Phones (style.css, up to 767px): a layout shows its list, and on a tap the picture and the card of the one picked,
    // with "← Results" back to the list where it was and ‹ › to the one before or after it in the list
    const narrow = () => window.matchMedia("(max-width: 767px)").matches;

    function initMobile(layout) {
        layout.classList.add("sdcf-mobile-ready");
        const list = layout.querySelector(".sdcf-col-list");
        if (!list) return;
        let picked = null;
        let listScroll = 0;

        const filled = (item) => !!item && item.textContent.trim() !== "";
        const show = () => {
            if (!narrow() || layout.classList.contains("sdcf-show-card")) return;
            listScroll = window.scrollY;
            layout.classList.add("sdcf-show-card");
            layout.scrollIntoView({block: "start"});
        };

        // a row of a list, or a card of a gallery: kept as its place in that list, since Gradio redraws the rows
        // Gradio's dataframe draws a second table to measure its columns: the rows are the last table's
        const rowsOf = (root) => {
            const tables = root.querySelectorAll("table");
            return tables.length ? [...tables[tables.length - 1].querySelectorAll("tbody tr")] : [];
        };
        const itemsIn = (kind, root) => (kind === "row" ? rowsOf(root) : [...root.querySelectorAll(".civmodelcard")]);
        const itemsOf = (p) => (p && p.root.isConnected ? itemsIn(p.kind, p.root) : []);
        list.addEventListener("click", (ev) => {
            const item = ev.target.closest("tbody tr, .civmodelcard");
            if (!filled(item)) return;
            const kind = item.matches("tr") ? "row" : "card";
            // the Gradio component holding it, which outlives the rows it redraws
            const root = item.closest(kind === "row" ? ".gradio-dataframe" : ".gradio-html") || item.parentElement;
            if (!root) return;
            const index = itemsIn(kind, root).indexOf(item);
            if (index < 0) return;
            picked = {kind, root, index};
            setTimeout(show, 0);
        });

        layout.querySelector(".sdcf-back")?.addEventListener("click", () => {
            layout.classList.remove("sdcf-show-card");
            setTimeout(() => window.scrollTo(0, listScroll), 0);
        });

        const step = (dir) => {
            if (!picked) return;
            // Gradio's table takes no click while hidden, and redraws its rows when shown: the list shows for the
            // click alone, and the rows are read once it shows
            const shown = layout.classList.contains("sdcf-show-card");
            layout.classList.remove("sdcf-show-card");
            const next = itemsOf(picked)[picked.index + dir];
            if (filled(next)) {
                picked.index += dir;
                // a list row is picked by a click on one of its cells, a gallery card by a click on the card
                (picked.kind === "row" ? next.querySelector("td") || next : next).click();
            }
            if (shown) layout.classList.add("sdcf-show-card");
            window.scrollTo(0, layout.getBoundingClientRect().top + window.scrollY);
        };
        // after the button's own click is over: Gradio's table takes a click outside it as leaving the table
        layout.querySelector(".sdcf-prev")?.addEventListener("click", () => setTimeout(() => step(-1), 0));
        layout.querySelector(".sdcf-next")?.addEventListener("click", () => setTimeout(() => step(1), 0));

        // grown past a phone's width: the list comes back beside the card
        window.matchMedia("(max-width: 767px)").addEventListener("change", (ev) => {
            if (!ev.matches) layout.classList.remove("sdcf-show-card");
        });
    }

    onUiLoaded(() => {
        app().querySelectorAll(".sdcf-layout").forEach(initMobile);
        if (!window.sdcfInExtraNetworks()) return;
        const root = app().querySelector("#sdcf_root");
        if (!root) return;
        document.body.classList.add("sdcf-in-extra-networks");
        const topButton = app().querySelector("#tab_sd_character_finder-button")
            || [...app().querySelectorAll("#tabs > .tab-nav > button")].find((b) => b.textContent.trim() === "SD Character Finder");
        if (topButton) topButton.style.display = "none";

        const mount = () => {
            const current = typeof get_uiCurrentTabContent === "function" ? get_uiCurrentTabContent() : null;
            const tab = current && current.id === "tab_img2img" ? "img2img" : current && current.id === "tab_txt2img" ? "txt2img" : null;
            // on another top-level tab the UI stays where it was, ready for the next visit
            const pane = app().querySelector(`#${tab || promptTab()}_character_finder`);
            if (pane && root.parentElement !== pane) pane.append(root);
        };
        mount();
        if (typeof onUiTabChange === "function") onUiTabChange(mount);
    });
})();
