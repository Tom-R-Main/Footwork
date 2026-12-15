// Fixed function for an isolated world. The only argument is the URL already
// bound by the owner. Never read names, text, values, URLs of links or DOM IDs.
function inspectFootworkSurface(expectedURL) {
    "use strict";
    if (window !== window.top || document.URL !== expectedURL ||
        !/^https?:\/\//.test(expectedURL) || self.origin !== location.origin) return null;
    const nodes = [], depths = [], gaps = new Set();
    const deadline = performance.now() + 200;
    let remaining = 2048, stopped = false;
    const roles = new Set((
        "group region navigation main toolbar tablist tab tabpanel list listitem tree treeitem " +
        "table grid treegrid rowgroup row cell gridcell columnheader rowheader " +
        "menu menubar menuitem menuitemcheckbox menuitemradio listbox option dialog alertdialog " +
        "button link checkbox radio switch slider combobox textbox searchbox spinbutton scrollbar"
    ).split(" "));
    const tags = new Map(Object.entries({
        nav: "navigation", main: "main", section: "region", table: "table", tr: "row", td: "cell",
        th: "columnheader", button: "button", dialog: "dialog", select: "combobox", option: "option",
        textarea: "textbox", ul: "list", ol: "list", li: "listitem", menu: "menu", summary: "button",
    }));
    const input = new Map(Object.entries({
        radio: "radio", checkbox: "checkbox", button: "button", submit: "button", reset: "button",
        search: "searchbox", number: "spinbutton", range: "slider",
    }));
    const attr = (el, name) => Element.prototype.getAttribute.call(el, name);
    const intersect = (a, b) => [Math.max(a[0], b[0]), Math.max(a[1], b[1]),
                                  Math.min(a[2], b[2]), Math.min(a[3], b[3])];
    const visible = box => box[2] > box[0] && box[3] > box[1];
    function emit(role, parent, box, el) {
        const depth = parent < 0 ? 1 : depths[parent] + 1;
        if (nodes.length >= 256 || depth > 24) {
            gaps.add(nodes.length >= 256 ? "node_limit" : "depth_limit");
            stopped = true;
            return -1;
        }
        depths.push(depth);
        const x = Math.floor(box[0]), y = Math.floor(box[1]);
        const node = {role, parent, bounds: [x, y, Math.ceil(box[2]) - x, Math.ceil(box[3]) - y]};
        if (role === "row") {
            const index = attr(el, "aria-rowindex");
            if (/^[1-9][0-9]{0,9}$/.test(index) && Number(index) <= 2147483647) {
                node.row_index = Number(index);
            }
        }
        if (el) {
            for (const key of ["selected", "expanded", "disabled"]) {
                const value = attr(el, "aria-" + key);
                if (value === "true" || value === "false") node[key] = value === "true";
            }
            if (attr(el, "disabled") !== null) node.disabled = true;
        }
        return nodes.push(node) - 1;
    }
    function children(root, parent, view, depth) {
        for (let el = root.firstElementChild; el && !stopped; el = el.nextElementSibling) {
            visit(el, parent, view, depth);
        }
    }
    function visit(el, parent, view, depth) {
        if (--remaining < 0 || performance.now() > deadline) {
            gaps.add(remaining < 0 ? "visit_limit" : "time_limit");
            stopped = true;
            return;
        }
        if (depth > 24) {
            gaps.add("depth_limit");
            return;
        }
        const tag = el.localName;
        if (["script", "style", "template", "noscript", "head", "svg", "canvas"].includes(tag)) return;
        if (attr(el, "hidden") !== null || attr(el, "aria-hidden") === "true" ||
            attr(el, "inert") !== null) return;
        if (["data-private", "data-footwork-private", "data-sensitive"].some(k => attr(el, k) !== null) ||
            (tag === "input" && el.type === "password")) {
            gaps.add("private_subtree");
            return;
        }
        const style = view.win.getComputedStyle(el);
        if (style.display === "none" || style.visibility !== "visible" ||
            style.contentVisibility === "hidden" || Number(style.opacity) === 0) return;
        const r = el.getBoundingClientRect();
        const x = view.x + r.left, y = view.y + r.top;
        const box = intersect(view.clip, [x, y, x + r.width, y + r.height]);
        const shown = visible(box);
        const transformed = view.transformed || style.transform !== "none" ||
            style.rotate !== "none" || style.scale !== "none" || Number(style.zoom) !== 1;
        if (tag === "iframe" || tag === "frame") {
            if (!shown) return;
            // No CDP traversal into child targets. contentDocument is null at an
            // origin boundary, including sandboxed documents with opaque origins.
            const id = emit("frame", parent, box, null);
            if (stopped) return;
            if (transformed) {
                nodes[id].access = "unsupported_geometry";
                gaps.add("unsupported_geometry");
                return;
            }
            nodes[id].access = "opaque";
            let doc, win;
            try {
                doc = el.contentDocument;
                win = doc && doc.defaultView;
                if (!win || win.origin !== self.origin ||
                    (win.location.origin !== self.origin &&
                     !["about:blank", "about:srcdoc"].includes(win.location.href))) {
                    gaps.add("opaque_frame");
                    return;
                }
            } catch {
                gaps.add("opaque_frame");
                return;
            }
            nodes[id].access = "same_origin";
            const fx = x + el.clientLeft, fy = y + el.clientTop;
            const clip = intersect(box, [fx, fy, fx + win.innerWidth, fy + win.innerHeight]);
            if (visible(clip)) children(doc, id, {win, x: fx, y: fy, clip, transformed: false}, depth + 1);
            return;
        }
        const declared = (attr(el, "role") || "").slice(0, 32).trim().toLowerCase().split(/\s+/)[0];
        let role = roles.has(declared) ? declared : tags.get(tag);
        if (tag === "a" && attr(el, "href") !== null) role ||= "link";
        if (tag === "input") role ||= input.get(el.type) || "textbox";
        if (el.isContentEditable) role ||= "textbox";
        if (attr(el, "popover") !== null && !role) role = "popover";
        if (shown && role) parent = emit(role, parent, box, el);
        if (stopped || el.isContentEditable || ["textarea", "input", "select", "object", "embed"].includes(tag)) {
            return;
        }
        // Clip against every scrolling ancestor, even unreported layout wrappers.
        const clip = view.clip.slice();
        if (style.display !== "contents") {
            for (const [axis, overflow, start, extent] of [
                [0, style.overflowX, x + el.clientLeft, el.clientWidth],
                [1, style.overflowY, y + el.clientTop, el.clientHeight],
            ]) {
                if (overflow !== "visible") {
                    clip[axis] = Math.max(clip[axis], start);
                    clip[axis + 2] = Math.min(clip[axis + 2], start + extent);
                }
            }
        }
        if (!visible(clip)) return;
        const next = {...view, clip, transformed};
        if (el.shadowRoot) {
            if (!shown) {
                gaps.add("unlocated");
                return;
            }
            const id = emit("shadow", parent, box, null);
            if (!stopped) children(el.shadowRoot, id, next, depth + 1);
            return;
        }
        if (tag === "slot" && el.getRootNode().host) {
            if (el.getRootNode().host.childElementCount > remaining) {
                gaps.add("unsupported_slot");
                return;
            }
            const assigned = el.assignedElements();
            if (assigned.length) {
                for (const child of assigned) {
                    if (stopped) return;
                    visit(child, parent, next, depth + 1);
                }
                return;
            }
        }
        children(el, parent, next, depth + 1);
    }
    children(document, -1, {win: window, x: 0, y: 0, clip: [0, 0, innerWidth, innerHeight],
                            transformed: false}, 1);
    return {nodes, gaps: Array.from(gaps)};
}
