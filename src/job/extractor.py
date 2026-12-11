import itertools
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, TypedDict, cast

from playwright.sync_api import ElementHandle, Error, Frame, Page

from .browser import frame_visible, origin_or_none
from .form_scope import FORM_IN_SCOPE
from .mapper import CONSENT, KEY_BY_LABEL, normalized
from .schemas import FieldMetadata, Kind, Option

# Shared with execution for live revalidation. References, URLs and native option
# values in this descriptor are browser-local, never model or report metadata.
DESCRIBE = r"""
el => {
    const cap = (text, size = 240) => (text || '').trim().slice(0, size);
    const hidden = '[hidden],[inert],[aria-hidden=true i]';
    const shown = node => !node.closest(hidden) &&
        node.checkVisibility({opacityProperty: true, visibilityProperty: true}) &&
        Array.from(node.getClientRects()).some(r => r.width > 0 && r.height > 0);
    const disabled = node => node.matches(':disabled,[readonly]') ||
        !!node.closest('[aria-disabled=true i],[aria-readonly=true i]');
    const controls = 'input,select,textarea,button,[contenteditable]:not([contenteditable=false]),' +
        '[role=combobox],[role=listbox],[role=checkbox],[role=switch],[role=radio],[role=spinbutton],[role=textbox]';
    // Read rendered text, never live control values, selected options, or hidden markup.
    const text = node => {
        if (!node || !shown(node) || node.matches(controls)) return '';
        let result = '';
        const walker = document.createTreeWalker(node, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
            acceptNode(child) {
                if (child.nodeType === Node.TEXT_NODE) return NodeFilter.FILTER_ACCEPT;
                return child.matches(`${controls},script,style,template,svg,${hidden}`) ||
                    !child.checkVisibility({opacityProperty: true, visibilityProperty: true})
                    ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP;
            }
        });
        while (walker.nextNode()) {
            const part = walker.currentNode.textContent.replace(/\s+/g, ' ').trim();
            if (part) result += (result ? ' ' : '') + part;
            if (result.length > 240) return result.slice(0, 241);
        }
        return result;
    };
    const errorIdRe = /(?:^|[-_.])(?:error|err|errormsg|validation|invalid)(?:$|[-_.]\d*$)/i;
    const isErrorOnlyRef = id => {
        if (!id) return false;
        const matches = document.querySelectorAll(`#${CSS.escape(id)}`);
        if (matches.length > 1) return false;
        if (matches.length === 0) return errorIdRe.test(id);
        const target = matches[0];
        if (text(target)) return false;
        const cls = typeof target.className === 'string' ? target.className : '';
        return errorIdRe.test(id) || target.getAttribute('role') === 'alert' ||
            target.hasAttribute('aria-live') ||
            /(?:^|[-_\s])(?:error|invalid|validation)(?:$|[-_\s])/i.test(cls);
    };
    const names = node => {
        const refs = (node.getAttribute('aria-labelledby') || '').trim();
        const ids = refs ? refs.split(/\s+/) : [];
        const parts = ids.slice(0, 8).map(id => {
            const matches = document.querySelectorAll(`#${CSS.escape(id)}`);
            return matches.length === 1 ? text(matches[0]) : '';
        });
        const badIdCount = ids.length > 8 || new Set(ids).size !== ids.length;
        const errorOnlyLabelledBy = !badIdCount && ids.length > 0 &&
            parts.every(t => !t) && ids.every(isErrorOnlyRef);
        const native = Array.from(node.labels || [], text);
        const aria = node.getAttribute('aria-label')?.trim() || '';
        const groups = [parts, [aria].filter(Boolean), native].filter(g => g.length);
        const nonRefGroups = [[aria].filter(Boolean), native].filter(g => g.length);
        const dupOwnId = !!(node.id && document.querySelectorAll(`#${CSS.escape(node.id)}`).length !== 1);
        const otherInvalid = badIdCount || dupOwnId || nonRefGroups.some(g => g.some(t => !t));
        const invalid = otherInvalid || groups.some(g => g.some(t => !t));
        const overlong = groups.some(g => g.some(t => t.length > 160));
        return {
            groups, nonRefGroups, native: cap(native.join(' ')),
            multiNative: native.length > 1, invalid: !!invalid, otherInvalid: !!otherInvalid,
            errorOnlyLabelledBy, overlong: !!overlong,
        };
    };
    const hasBoundFor = item => {
        const target = (item.getAttribute('for') || '').trim();
        return target !== '' && !!document.getElementById(target);
    };
    // Only the caption of a local row, never text of a form or arbitrary ancestor.
    // Allow up to 3 single-control wrapper <div>s, as in <div><label>...</label><div><div class="with-icons"><input>.
    const nearby = node => {
        const captions = [];
        let shared = false;
        let corroborated = false;
        let fromLabel = false;
        let trailingText = false;
        const refsRaw = (node.getAttribute('aria-labelledby') || '').trim();
        const refs = refsRaw ? refsRaw.split(/\s+/) : [];
        // Responsive layouts may hide the heading and show exactly the same
        // prompt as a placeholder. Never derive a name from hidden text alone.
        const prompt = (node.getAttribute('placeholder') || '').trim();
        const repeatsPrompt = item => prompt && item.nodeType === Node.ELEMENT_NODE &&
            item.matches('h1,h2,h3,h4,h5,h6') && !item.childElementCount &&
            item.textContent.trim() === prompt;
        const caption = item => {
            if (repeatsPrompt(item)) return prompt;
            if (item.nodeType === Node.TEXT_NODE) return item.textContent.trim();
            if (!item.matches('label,span,b,strong,p,div,h1,h2,h3,h4,h5,h6') ||
                item.querySelector(`${controls},a,section,article,form`) ||
                (item.matches('label') && item.control && item.control !== node) ||
                (item.matches('label') && hasBoundFor(item) && item.control !== node)) return '';
            return text(item);
        };
        const isActiveControl = c => shown(c) ||
            (c.matches('input[type=radio],input[type=checkbox]') && Array.from(c.labels || []).some(shown));
        let branch = node;
        for (let depth = 0; depth < 4 && branch?.parentElement; depth++, branch = branch.parentElement) {
            const row = branch.parentElement;
            if (row.matches('label') && row.control === node) continue;
            if (!row.matches('div,li,p,td,dd')) break;
            const pieces = Array.from(row.childNodes).filter(item =>
                item.nodeType === Node.TEXT_NODE ? item.textContent.trim() :
                    item.nodeType === Node.ELEMENT_NODE && (shown(item) || repeatsPrompt(item)));
            const idx = pieces.indexOf(branch);
            if (idx < 0) break;
            const before = pieces.slice(0, idx);
            if (!before.length) {
                if (!row.matches('div')) break;
                if (Array.from(row.querySelectorAll(controls)).filter(isActiveControl).length > 1) break;
                if (pieces.slice(idx + 1).some(p =>
                    p.nodeType === Node.TEXT_NODE ? p.textContent.trim() : text(p))) {
                    trailingText = true;
                }
                continue;
            }
            const titles = before.map(caption);
            if (titles[0] && Array.from(row.querySelectorAll(controls)).filter(isActiveControl).length !== 1) {
                shared = true;
                break;
            }
            if (!titles.every(Boolean)) break;
            for (const [i, item] of before.entries()) {
                // Native/ARIA fragments are already composed by their association.
                if (item.control !== node && !(item.id && refs.includes(item.id))) captions.push(titles[i]);
            }
            if (captions.length && (pieces.at(-1) !== branch || trailingText)) shared = true;
            fromLabel = !shared && captions.length === 1 && before.length === 1 &&
                before[0].nodeType === Node.ELEMENT_NODE && before[0].matches('label');
            if (!shared && captions.length === 1 && prompt &&
                captions[0].replace(/\s+/g, ' ').trim().toLowerCase() ===
                prompt.replace(/\s+/g, ' ').trim().toLowerCase()) {
                corroborated = true;
            }
            break;
        }
        return {captions, shared, corroborated, fromLabel};
    };
    const styledRadioLabel = node => {
        if (node.tagName !== 'INPUT' || node.type !== 'radio' || node.closest(hidden)) return null;
        if (!node.parentElement || !shown(node.parentElement)) return null;
        const labels = Array.from(node.labels || []);
        if (labels.length !== 1) return null;
        const lbl = labels[0];
        if (lbl.control !== node || !shown(lbl)) return null;
        if (lbl.closest('a[href],button,[contenteditable=true]')) return null;
        if (lbl.querySelector('a,button,select,textarea,[contenteditable]')) return null;
        if (Array.from(lbl.querySelectorAll('input')).some(inp => inp !== node)) return null;
        return text(lbl) ? lbl : null;
    };
    const commonAncestor = nodes => {
        if (!nodes.length) return null;
        let anc = nodes[0].parentElement;
        while (anc && !nodes.every(n => anc.contains(n))) anc = anc.parentElement;
        return anc;
    };
    const form = 'form' in el ? el.form : el.closest('form');
    const nearbyRadio = groupRadios => {
        if (groupRadios.length < 2) return {captions: [], shared: false, corroborated: false};
        const radioSet = new Set(groupRadios);
        const labelNodes = groupRadios.flatMap(r => Array.from(r.labels || []));
        const groupBox = commonAncestor([...groupRadios, ...labelNodes]);
        if (!groupBox || groupBox === form || !groupBox.matches('div,li,dd,td,fieldset')) {
            return {captions: [], shared: false, corroborated: false};
        }
        const onlyGroupControls = container => {
            for (const c of container.querySelectorAll(controls)) {
                if (radioSet.has(c)) continue;
                if (shown(c) || c.matches('input[type=radio]') ||
                    (c.matches('input[type=checkbox],input[type=file]') && Array.from(c.labels || []).some(shown))) {
                    return false;
                }
            }
            for (const l of container.querySelectorAll('label')) {
                if (l.control && !radioSet.has(l.control) && shown(l)) return false;
            }
            return true;
        };
        if (!onlyGroupControls(groupBox)) {
            return {captions: [], shared: true, corroborated: false};
        }
        const radioCaption = item => {
            if (item.nodeType === Node.TEXT_NODE) return item.textContent.trim();
            if (!item.matches('p,span,b,strong,div,h1,h2,h3,h4,h5,h6,label') ||
                item.querySelector(`${controls},a,section,article,form`) ||
                (item.matches('label') && (item.control || hasBoundFor(item)))) return '';
            return text(item);
        };
        const extractBefore = (container, firstIdx, lastIdx, pieces) => {
            if (firstIdx <= 0) return null;
            if (!onlyGroupControls(container)) return {captions: [], shared: true, corroborated: false};
            const before = pieces.slice(0, firstIdx);
            const titles = before.map(radioCaption);
            if (!titles.every(Boolean)) return {captions: [], shared: true, corroborated: false};
            const trailing = lastIdx !== pieces.length - 1;
            return {captions: titles, shared: trailing, corroborated: !trailing && titles.length === 1};
        };
        const boxPieces = Array.from(groupBox.childNodes).filter(item =>
            item.nodeType === Node.TEXT_NODE ? item.textContent.trim() :
                item.nodeType === Node.ELEMENT_NODE && (shown(item) || groupRadios.some(r => item === r || item.contains(r))));
        const itemIndices = [];
        for (let i = 0; i < boxPieces.length; i++) {
            const p = boxPieces[i];
            if (groupRadios.some(r => p === r || p.contains(r)) || labelNodes.some(l => p === l || p.contains(l))) {
                itemIndices.push(i);
            }
        }
        if (itemIndices.length) {
            const first = itemIndices[0];
            const last = itemIndices[itemIndices.length - 1];
            if (itemIndices.length !== (last - first + 1)) {
                return {captions: [], shared: true, corroborated: false};
            }
            if (first > 0 || last < boxPieces.length - 1) {
                const res = extractBefore(groupBox, first, last, boxPieces);
                if (res) return res;
                if (last < boxPieces.length - 1) return {captions: [], shared: true, corroborated: false};
            }
        }
        let branch = groupBox;
        for (let depth = 0; depth < 2; depth++, branch = branch.parentElement) {
            const row = branch.parentElement;
            if (!row || row === form || !row.matches('div,li,dd,td')) break;
            if (!onlyGroupControls(row)) {
                return {captions: [], shared: true, corroborated: false};
            }
            const pieces = Array.from(row.childNodes).filter(item =>
                item.nodeType === Node.TEXT_NODE ? item.textContent.trim() :
                    item.nodeType === Node.ELEMENT_NODE && shown(item));
            const idx = pieces.indexOf(branch);
            if (idx < 0) break;
            if (idx === 0) {
                if (pieces.length > 1) return {captions: [], shared: true, corroborated: false};
                continue;
            }
            const res = extractBefore(row, idx, idx, pieces);
            if (res) return res;
            break;
        }
        return {captions: [], shared: false, corroborated: false};
    };
    const group = el.closest('fieldset');
    const legend = text(group?.querySelector(':scope > legend'));
    const radio = el.type === 'radio' && el.tagName === 'INPUT';
    const radios = radio && el.name ? Array.from(form?.elements || document.querySelectorAll('input[type=radio]'))
        .filter(node => node.type === 'radio' && node.name === el.name && node.form === el.form) : [el];
    const styledRadio = radio && radios.length >= 2 && !radios.some(shown) &&
        radios.every(node => !!styledRadioLabel(node));
    const own = names(el);
    // Native labels on radios name *options*, not the group question.
    const local = radio ? (legend ? {captions: [], shared: false, corroborated: false, fromLabel: false} : nearbyRadio(radios)) : nearby(el);
    const ignoreErrorRefs = !radio && own.errorOnlyLabelledBy && !own.otherInvalid &&
        ((local.fromLabel && !local.shared && local.captions.length === 1) ||
            (!own.multiNative && !!own.native));
    const ownGroups = ignoreErrorRefs ? own.nonRefGroups : own.groups;
    const ownInvalid = ignoreErrorRefs ? own.otherInvalid : own.invalid;
    const semantic = radio ? (legend ? [[legend]] : []) : ownGroups;
    const invalid = (radio ? radios.some(r => r.closest('fieldset') !== group) || (local.shared && !semantic.length) :
        ownInvalid || (local.shared && !semantic.length)) ||
        ['placeholder', 'title', 'id', 'name'].some(a => (el.getAttribute(a) || '').length > 240);
    const role = el.getAttribute('role');
    const fieldControls = 'input:not([type=hidden i],[type=button i],[type=submit i],[type=reset i],[type=image i]),' +
        'select,textarea,[contenteditable]:not([contenteditable=false]),' +
        '[role=combobox],[role=listbox],[role=checkbox],[role=switch],[role=radio],[role=spinbutton],[role=textbox]';
    const pairedHiddenSelect = node => {
        if (role || node.tagName !== 'INPUT' || !['text', 'search'].includes(node.type) || !shown(node)) {
            return false;
        }
        const ownLabel = Array.from(node.labels || [], text).join(' ').trim().toLowerCase();
        const nodeName = (node.getAttribute('name') || '').trim();
        let box = node.parentElement;
        for (let depth = 0; depth < 4 && box && box !== form; depth++, box = box.parentElement) {
            if (!box.matches('div,span,li,dd,td,p,label')) break;
            const hiddenSelects = Array.from(box.querySelectorAll('select'))
                .filter(s => s.form === form && !shown(s));
            if (!hiddenSelects.length) continue;
            if (hiddenSelects.length > 1) return false;
            const sel = hiddenSelects[0];
            const otherVisible = Array.from(box.querySelectorAll(fieldControls))
                .some(c => c !== node && shown(c));
            if (otherVisible) return false;
            const selLabel = Array.from(sel.labels || [], text).join(' ').trim().toLowerCase();
            if (ownLabel && selLabel && ownLabel !== selLabel) return false;
            const idPaired = !!(sel.id && node.id &&
                (node.id.startsWith(`${sel.id}-`) || node.id.startsWith(`${sel.id}_`)));
            const selName = (sel.getAttribute('name') || '').trim();
            const namePaired = !nodeName || (!!selName && nodeName === selName);
            return idPaired || namePaired;
        }
        return false;
    };
    const kind = role === 'combobox' ? 'combobox' : role ? 'unsupported' :
        pairedHiddenSelect(el) ? 'unsupported' :
        el.tagName === 'TEXTAREA' ? 'textarea' : el.tagName === 'SELECT' ?
        (el.multiple ? 'multi-select' : 'select') : el.tagName === 'INPUT' ? el.type : 'unsupported';
    const labelledFile = kind === 'file' && !!own.native &&
        !el.closest('[inert]') &&
        !!el.parentElement && shown(el.parentElement);
    let widget = null;
    let options = kind === 'radio' ? radios : el.options || [];
    if (kind === 'combobox') {
        const id = (el.getAttribute('aria-controls') || '').trim();
        const list = id && !/\s/.test(id) ? document.getElementById(id) : null;
        const mode = el.tagName === 'BUTTON' && el.type === 'button' ? 'button' :
            el.tagName === 'INPUT' && ['text', 'search'].includes(el.type) &&
            el.getAttribute('aria-autocomplete') === 'list' ? 'search' : null;
        if (mode && list?.getAttribute('role') === 'listbox' &&
            document.querySelectorAll(`#${CSS.escape(id)}`).length === 1 &&
            Array.from(document.querySelectorAll('[role=combobox][aria-controls]'))
                .filter(node => node.getAttribute('aria-controls').trim() === id).length === 1 &&
            (!list.closest('form') || list.closest('form') === form) &&
            !list.closest('button,a[href],label,[contenteditable=true]')) {
            const multiple = list.getAttribute('aria-multiselectable') === 'true';
            const expanded = el.getAttribute('aria-expanded');
            if ((mode === 'button' || !multiple) && ['true', 'false'].includes(expanded)) {
                widget = {mode, listbox: id, multiple, open: expanded === 'true' && shown(list)};
                options = Array.from(list.querySelectorAll('[role=option]'))
                    .filter(node => node.closest('[role=listbox]') === list);
            }
        }
    }
    const alternates = form ? Array.from(document.querySelectorAll('button[formaction],input[formaction]'))
        .filter(node => node.form === form && ['submit', 'image'].includes(node.type))
        .slice(0, 41).map(node => node.formAction) : [];
    const descRaw = (el.getAttribute('aria-describedby') || '').trim();
    const description = (descRaw ? descRaw.split(/\s+/, 8) : [])
        .map(id => text(document.getElementById(id))).join(' ');
    const inScope = (FORM_IN_SCOPE)(el, form);
    return {
        connected: el.isConnected, primary: !radio || radios[0] === el,
        semantic, structural: local.captions, corroborated: local.corroborated,
        styledRadio, labelledFile, invalid, overlong: !radio && own.overlong, context: cap(`${legend} ${description}`),
        multiNative: !radio && own.multiNative,
        inScope, nativeLabel: own.native,
        name: el.getAttribute('name'), elementId: el.id, effectiveOrigin: self.origin,
        placeholder: cap(el.getAttribute('placeholder')), title: cap(el.getAttribute('title')),
        kind, required: radios.some(node => node.required) || el.getAttribute('aria-required') === 'true',
        disabled: disabled(el), visible: shown(el) || styledRadio,
        destination: form ? (form.action || null) : (inScope ? self.location.href : null), alternates, widget,
        options: Array.from(options).slice(0, 41).map(node => {
            const info = radio ? names(node) : null;
            const labels = info?.groups.map(group => cap(group.join(' '))) || [];
            const radioVisible = radio && (shown(node) || (styledRadio && !!styledRadioLabel(node)));
            return {
                label: radio ? labels[0] || '' : widget ? cap(node.getAttribute('aria-label') || node.innerText) : cap(node.label),
                disabled: disabled(node) || !!node.closest('optgroup[disabled]') ||
                    (node.matches('option') && (!!node.closest(hidden) || getComputedStyle(node).display === 'none')) ||
                    (widget?.open && !shown(node)) ||
                    (radio && (!radioVisible || info.invalid || info.overlong || new Set(labels).size !== 1)) ||
                    (!!widget && (!node.id || document.querySelectorAll(`#${CSS.escape(node.id)}`).length !== 1 ||
                        !node.matches('div,li,span,button[type=button]') ||
                        !!node.closest('a[href],label,[contenteditable=true],button:not([type=button])') ||
                        !!node.querySelector('a,button,input,select,textarea,[contenteditable]') ||
                        !['true', 'false'].includes(node.getAttribute('aria-selected')))),
                value: widget ? node.id : node.value
            };
        })
    };
}
""".replace("FORM_IN_SCOPE", FORM_IN_SCOPE)

CONTROLS = (
    "input:not([type=hidden i],[type=submit i],[type=button i],[type=reset i],[type=image i]),"
    "textarea, select, [role=combobox], [role=checkbox], [role=switch], "
    "[role=radio], [role=spinbutton], [contenteditable=true]"
)
MAX_FIELDS = 80
MAX_OPTIONS = 40
MAX_FRAMES = 8


class RawOption(TypedDict):
    label: str
    disabled: bool
    value: str


class Widget(TypedDict):
    mode: Literal["button", "search"]
    listbox: str
    multiple: bool
    open: bool


class Descriptor(TypedDict):
    connected: bool
    primary: bool
    label: str
    labelSource: Literal["semantic", "structural", "hint", "ambiguous", "none"]
    corroborated: bool
    styledRadio: bool
    labelledFile: bool
    inScope: bool
    context: str
    nativeLabel: str
    name: str | None
    elementId: str
    effectiveOrigin: str
    placeholder: str
    title: str
    kind: str
    required: bool
    disabled: bool
    visible: bool
    destination: str | None
    alternates: list[str]
    options: list[RawOption]
    widget: Widget | None


@dataclass(frozen=True)
class Field:
    metadata: FieldMetadata
    control: ElementHandle
    frame: Frame
    top_origin: str | None
    frame_origin: str | None
    descriptor: Descriptor

    @property
    def identity(self) -> tuple[Frame, str, Kind]:
        data = self.descriptor
        name = data["elementId"] or data["name"] or self.metadata.label
        return (self.frame, name, self.metadata.kind)


@dataclass(frozen=True)
class Snapshot:
    fields: tuple[Field, ...]
    limited: bool


def clean_text(value: str) -> str:
    return " ".join(
        "".join(
            " " if unicodedata.category(char).startswith("C") else char
            for char in value
        ).split()
    )[:160]


def _hint(value: str) -> str:
    # Emit only a known field name, never a placeholder example or opaque ID.
    if not re.fullmatch(r"[\w\s-]+[:*]?", value.strip()):
        return ""
    if (plain := normalized(value)) in KEY_BY_LABEL:
        return plain
    words = normalized(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", value))
    return words if words in KEY_BY_LABEL else ""


def _label(
    groups: list[list[str]],
    structural: list[str],
    visible_hints: tuple[str, str],
    identifiers: tuple[str, str],
    multi_native: bool,
    invalid: bool,
    *,
    kind: str = "",
    overlong: bool = False,
    consent_context: str = "",
) -> tuple[str, Literal["semantic", "structural", "hint", "ambiguous", "none"]]:
    def meaning(text: str) -> str:
        words = normalized(text)
        key = KEY_BY_LABEL.get(words)
        return key.value if key else words

    semantic = []
    for i, parts in enumerate(groups):
        joined = " ".join(parts)
        meanings = {meaning(part) for part in parts}
        if len(meanings) == 1:
            joined = parts[0]
        elif (multi_native and i == len(groups) - 1) or any(
            normalized(part) in KEY_BY_LABEL for part in parts
        ):
            # "Email" + "address" is fine; "Email" + "Phone" is not.
            invalid |= normalized(joined) not in KEY_BY_LABEL
        semantic.append(joined)
    human = [(v, _hint(v)) for v in visible_hints if v.strip()]
    evidence = [
        *semantic,
        *structural,
        *(hint for _, hint in human if hint),
        *(hint for v in identifiers if (hint := _hint(v))),
    ]
    if not semantic and evidence:
        # A machine identifier must not override a different human-facing prompt.
        chosen = evidence[0]
        invalid |= any(
            meaning(hint) != meaning(chosen)
            if hint
            else v.strip().casefold() != chosen.strip().casefold()
            for v, hint in human
        )
    is_checkbox_consent = kind == "checkbox" and bool(
        CONSENT.search(normalized(" ".join((*evidence, consent_context))))
    )
    too_long = not is_checkbox_consent and (
        overlong or any(len(s) > 160 for s in evidence)
    )
    if (
        invalid
        or too_long
        or any(not normalized(s) for s in evidence)
        or len({meaning(s) for s in evidence}) > 1
    ):
        return "", "ambiguous"
    if semantic:
        return semantic[0], "semantic"
    if structural:
        return structural[0], "structural"
    return (evidence[0], "hint") if evidence else ("", "none")


def describe(control: ElementHandle) -> Descriptor:
    data = control.evaluate(DESCRIBE)
    corroborated = bool(data.pop("corroborated"))
    overlong = bool(data.pop("overlong"))
    consent_context = " ".join(
        (
            data["nativeLabel"],
            data["context"],
            re.sub(r"(?<=[a-z])(?=[A-Z])", " ", data["name"] or ""),
            re.sub(r"(?<=[a-z])(?=[A-Z])", " ", data["elementId"]),
            data["title"],
            data["placeholder"],
        )
    )
    data["label"], data["labelSource"] = _label(
        data.pop("semantic"),
        data.pop("structural"),
        (data["placeholder"], data["title"]),
        (data["name"] or "", data["elementId"]),
        data.pop("multiNative"),
        data.pop("invalid"),
        kind=data["kind"],
        overlong=overlong,
        consent_context=consent_context,
    )
    data["corroborated"] = data["labelSource"] == "structural" and corroborated
    return cast(Descriptor, data)


def describe_options(field_id: str, data: Descriptor) -> tuple[Option, ...]:
    return tuple(
        Option(
            id=f"{field_id}:{i}",
            label=clean_text(option["label"]),
            disabled=option["disabled"],
        )
        for i, option in enumerate(data["options"][:MAX_OPTIONS])
    )


def _controls(page_or_frame: Frame) -> list[ElementHandle]:
    array = page_or_frame.evaluate_handle(
        "([selector, limit]) => Array.from(document.querySelectorAll(selector)).slice(0, limit)",
        [CONTROLS, MAX_FIELDS + 1],
    )
    try:
        return [
            element
            for prop in array.get_properties().values()
            if (element := prop.as_element())
        ]
    finally:
        array.dispose()


_SNAPSHOT = itertools.count(1)


def extract(page: Page) -> Snapshot:
    prefix = f"s{next(_SNAPSHOT)}"
    top = origin_or_none(page.url)
    fields: list[Field] = []
    limited = len(page.frames) > MAX_FRAMES
    for frame in page.frames[:MAX_FRAMES]:
        try:
            if not frame_visible(frame):
                continue
            origin = origin_or_none(frame.url)
            controls = _controls(frame)
            limited |= len(controls) > MAX_FIELDS
            for control in controls[:MAX_FIELDS]:
                if len(fields) == MAX_FIELDS:
                    return Snapshot(tuple(fields), limited=True)
                data = describe(control)
                # Styled checkboxes and file inputs can have no hit box (or hidden/opacity:0)
                # while exposing a visible bound label. Report those as visible=False
                # manual-review entries; never write, click, or upload them.
                labelled_checkbox = data["kind"] == "checkbox" and bool(
                    data["nativeLabel"]
                )
                labelled_file = data["labelledFile"]
                if (
                    not data["primary"]
                    or not data["connected"]
                    or not (data["visible"] or labelled_checkbox or labelled_file)
                ):
                    continue
                kind = (
                    Kind(data["kind"])
                    if data["kind"] in Kind._value2member_map_
                    else Kind.UNSUPPORTED
                )
                if len(data["options"]) > MAX_OPTIONS:
                    kind = Kind.UNSUPPORTED
                field_id = f"{prefix}:{len(fields) + 1}"
                options = describe_options(field_id, data)
                metadata = FieldMetadata(
                    id=field_id,
                    label=clean_text(data["label"]),
                    placeholder=_hint(data["placeholder"]),
                    context=clean_text(data["context"]),
                    kind=kind,
                    required=data["required"],
                    options=options,
                )
                fields.append(Field(metadata, control, frame, top, origin, data))
        except Error:
            # Frames may disappear or navigate while metadata is being read.
            limited = True
    return Snapshot(tuple(fields), limited)
