# Read-only predicate shared by extraction and the executor's live descriptor.
# A field alias or a same-origin URL alone does not identify a recruitment form.
FORM_IN_SCOPE = r"""
(el, form) => {
    const ancillary = 'nav,header,footer,[role=navigation],[role=search],search';
    if (!form || !form.contains(el) || el.closest(ancillary) ||
        ('form' in el && el.form !== form)) return false;
    const tidy = value => (value || '').trim().toLowerCase().replace(/\s+/g, ' ');
    const recruitment = f => {
        if (f.closest(ancillary)) return false;
        const named = ['id', 'name', 'aria-label'].some(attr =>
            /^(?:(?:job|candidate)[ _-]?)?application(?:[ _-]?form)?$/.test(tidy(f.getAttribute(attr))));
        return Array.from(f.querySelectorAll('button,input[type=submit i]')).some(b => {
            if (b.form !== f || b.type !== 'submit') return false;
            const label = tidy(b.getAttribute('aria-label') ||
                (b.tagName === 'INPUT' ? b.value : b.innerText));
            return /^(?:submit|send) (?:your |my |the )?(?:job )?application$/.test(label) ||
                /^(?:aplikuj(?: teraz)?|wyślij (?:swoją )?aplikację)$/.test(label) ||
                (named && /^(?:apply(?: now)?|submit|send)$/.test(label));
        });
    };
    return recruitment(form) &&
        !Array.from(document.forms).some(other => other !== form && recruitment(other));
}
"""
