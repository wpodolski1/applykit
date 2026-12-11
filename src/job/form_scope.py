# Read-only predicate shared by extraction and the executor's live descriptor.
# A field alias or a same-origin URL alone does not identify a recruitment form.
FORM_IN_SCOPE = r"""
(el, form) => {
    const ancillary = 'nav,header,footer,[role=navigation],[role=search],search';
    if (el.closest(ancillary)) return false;
    if (form && (!form.contains(el) || ('form' in el && el.form !== form))) return false;
    const hidden = '[hidden],[inert],[aria-hidden=true i]';
    const shown = node => !node.closest(hidden) &&
        node.checkVisibility({opacityProperty: true, visibilityProperty: true}) &&
        Array.from(node.getClientRects()).some(r => r.width > 0 && r.height > 0);
    const tidy = value => (value || '').trim().toLowerCase().replace(/\s+/g, ' ');
    const words = value => (value || '').replace(/([a-z])([A-Z])/g, '$1 $2')
        .toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
    const pad = value => ' ' + words(value) + ' ';
    const hasBoundFor = item => {
        const target = (item.getAttribute('for') || '').trim();
        return target !== '' && !!document.getElementById(target);
    };
    const controls = 'input,select,textarea,button,[contenteditable]:not([contenteditable=false]),' +
        '[role=combobox],[role=listbox],[role=checkbox],[role=switch],[role=radio],[role=spinbutton],[role=textbox]';
    const fieldControls = 'input:not([type=hidden i],[type=button i],[type=submit i],[type=reset i],[type=image i]),' +
        'select,textarea,[contenteditable]:not([contenteditable=false]),' +
        '[role=combobox],[role=listbox],[role=checkbox],[role=switch],[role=radio],[role=spinbutton],[role=textbox]';
    const visibleText = (node, limit = 600) => {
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
            if (result.length > limit) return result.slice(0, limit);
        }
        return result;
    };
    const buttonVisibleLabel = b => tidy(b.tagName === 'INPUT' ? b.value : b.innerText);
    const buttonLabel = b => tidy(b.getAttribute('aria-label') ||
        (b.tagName === 'INPUT' ? b.value : b.innerText));
    const explicitSubmit = f => {
        const named = ['id', 'name', 'aria-label'].some(attr =>
            /^(?:(?:job|candidate)[ _-]?)?application(?:[ _-]?form)?$/.test(tidy(f.getAttribute(attr))));
        return Array.from(f.querySelectorAll('button,input[type=submit i]')).some(b => {
            if (b.form !== f || b.type !== 'submit') return false;
            const label = buttonLabel(b);
            return /^(?:submit|send) (?:your |my |the )?(?:job )?application$/.test(label) ||
                /^(?:aplikuj(?: teraz)?|wyślij (?:swoją )?aplikację)$/.test(label) ||
                (named && /^(?:apply(?: now)?|submit|send)$/.test(label));
        });
    };
    const negForm = /(?:^| )(?:search|login|log in|signin|sign in|auth|newsletter|subscrib\p{L}*|subscription|contact us|contactus|contact form|support|feedback|comment\p{L}*|checkout|cart|payment|billing)(?: |$)/u;
    const negButton = /^(?:subscribe|sign up|log in|sign in|search|szukaj|zaloguj(?: się)?|zapisz(?: się)?|subskrybuj)$/;
    const disqualified = f => {
        if (Array.from(f.querySelectorAll('input[type=password i]')).some(p => p.form === f && shown(p))) {
            return true;
        }
        if (Array.from(f.querySelectorAll('input[type=search i]')).some(s => s.form === f && shown(s))) {
            return true;
        }
        if (['id', 'name', 'aria-label'].some(attr => negForm.test(pad(f.getAttribute(attr))))) {
            return true;
        }
        return Array.from(f.querySelectorAll('button[type=submit i],button:not([type]),input[type=submit i],input[type=button i]'))
            .some(b => b.form === f && shown(b) && (b.tagName !== 'BUTTON' || b.type === 'submit') && negButton.test(buttonLabel(b)));
    };
    const hasGenericSubmit = f => Array.from(
        f.querySelectorAll('button,input[type=submit i],input[type=button i]')
    ).some(b => {
        if (b.form !== f || b.matches(':disabled') || b.closest('[aria-disabled=true i]') || !shown(b)) return false;
        if (b.tagName === 'BUTTON' && b.type !== 'submit') return false;
        return /^(?:wyślij|send|submit)$/.test(buttonLabel(b));
    });
    const rowCaption = node => {
        const caption = item => {
            if (item.nodeType === Node.TEXT_NODE) return item.textContent.trim();
            if (!item.matches('label,span,b,strong,p,div,h1,h2,h3,h4,h5,h6') ||
                item.querySelector(`${controls},a,section,article,form`) ||
                (item.matches('label') && item.control && item.control !== node) ||
                (item.matches('label') && hasBoundFor(item) && item.control !== node)) return '';
            return visibleText(item, 240);
        };
        const isActive = c => shown(c) ||
            (c.matches('input[type=radio],input[type=checkbox]') && Array.from(c.labels || []).some(shown));
        let branch = node;
        for (let depth = 0; depth < 4 && branch?.parentElement; depth++, branch = branch.parentElement) {
            const row = branch.parentElement;
            if (row.matches('label') && row.control === node) continue;
            if (!row.matches('div,li,p,td,dd')) break;
            const active = Array.from(row.querySelectorAll(controls)).filter(isActive);
            if (active.length !== 1) break;
            const pieces = Array.from(row.childNodes).filter(item =>
                item.nodeType === Node.TEXT_NODE ? item.textContent.trim() :
                    item.nodeType === Node.ELEMENT_NODE && shown(item));
            const idx = pieces.indexOf(branch);
            if (idx < 0) break;
            if (idx === 0) {
                if (!row.matches('div')) break;
                continue;
            }
            const titles = pieces.slice(0, idx).map(caption).filter(Boolean);
            if (titles.length) return titles.join(' ');
            break;
        }
        return '';
    };
    const contactSignals = (container, belongs) => {
        const emailControls = new Set();
        const firstControls = new Set();
        const lastControls = new Set();
        const fullNameControls = new Set();
        const phoneControls = new Set();
        const inputs = container.querySelectorAll(
            'input:not([type=hidden i],[type=submit i],[type=button i],[type=reset i],[type=image i],[type=checkbox i],[type=radio i],[type=file i]), textarea'
        );
        for (const c of inputs) {
            if (!belongs(c) || !shown(c) || c.matches(':disabled') || c.closest('[aria-disabled=true i]')) continue;
            const ac = tidy(c.getAttribute('autocomplete'));
            const labels = Array.from(c.labels || [], l => visibleText(l, 240)).filter(Boolean);
            const nearby = labels.length ? '' : rowCaption(c);
            const cues = pad([
                c.getAttribute('name'), c.id, c.getAttribute('placeholder'),
                c.getAttribute('aria-label'), ...labels, nearby
            ].filter(Boolean).join(' '));
            if (c.type === 'email' || ac.includes('email') || / (?:email|e mail) /u.test(cues)) {
                emailControls.add(c);
            }
            if (/(?:^| )given-name(?: |$)/.test(ac) || / (?:first name|given name|imię|imie) /u.test(cues)) {
                firstControls.add(c);
            }
            if (/(?:^| )family-name(?: |$)/.test(ac) || / (?:last name|family name|surname|nazwisko) /u.test(cues)) {
                lastControls.add(c);
            }
            if (/(?:^| )name(?: |$)/.test(ac) || / (?:full name) /u.test(cues)) {
                fullNameControls.add(c);
            }
            if (c.type === 'tel' || /(?:^| )tel(?:-[a-z]+)?(?: |$)/.test(ac) ||
                / (?:phone|phone number|telephone|mobile|telefon|numer telefonu|telefon komórkowy) /u.test(cues)) {
                phoneControls.add(c);
            }
        }
        const otherControls = new Set([...firstControls, ...lastControls, ...fullNameControls, ...phoneControls]);
        const hasPair = Array.from(emailControls).some(e => Array.from(otherControls).some(o => o !== e));
        const buckets = [emailControls, firstControls, lastControls, phoneControls].filter(s => s.size > 0).length;
        const distinctCore = new Set([...emailControls, ...firstControls, ...lastControls, ...phoneControls]);
        const hasThreeCoreIdentity = emailControls.size > 0 && buckets >= 3 && distinctCore.size >= 3;
        return {hasPair, hasThreeCoreIdentity};
    };
    const hasCandidateContacts = f => contactSignals(f, c => c.form === f).hasPair;
    const cvRe = / (?:cv|resume|résumé|curriculum vitae|życiorys|zyciorys) /u;
    const hasCvUpload = (container, belongs) => {
        for (const inp of container.querySelectorAll('input[type=file i]')) {
            if (!belongs(inp) || inp.closest('[inert]')) continue;
            const inpShown = shown(inp);
            const labels = Array.from(inp.labels || [], l => visibleText(l, 240)).filter(Boolean);
            let wrapperText = '';
            if (!inp.closest(hidden)) {
                let box = inp.parentElement;
                for (let depth = 0; depth < 2 && box && box !== container; depth++, box = box.parentElement) {
                    if (!box.matches('div,li,p,td,dd,label')) break;
                    const others = Array.from(box.querySelectorAll(fieldControls))
                        .some(c => c !== inp && (shown(c) || c.matches('input[type=file i]')));
                    if (others) break;
                    const txt = visibleText(box, 240);
                    if (txt) wrapperText = txt;
                }
            }
            if (!inpShown && !labels.length && !wrapperText) continue;
            const cues = pad((inpShown
                ? [inp.getAttribute('name'), inp.id, inp.getAttribute('aria-label'), ...labels, wrapperText]
                : [...labels, wrapperText]
            ).filter(Boolean).join(' '));
            if (cvRe.test(cues)) return true;
        }
        return false;
    };
    const consentRe = /(?<![\p{L}\p{N}])(?:consent\p{L}*|privacy|gdpr|personal data|agree|accept|rodo|zgod\p{L}*|zgadz\p{L}*|przetwarzan\p{L}*|danych osobowych|oświadcz\p{L}*|wyrażam)/u;
    const recruitRe = /(?<![\p{L}\p{N}])(?:recruit\p{L}*|hiring|candidate|applicant|job application|employment|rekrutacj\p{L}*|kandydat\p{L}*|aplikacj\p{L}*|zatrudnieni\p{L}*)/u;
    const isRecruitConsent = txt => {
        const lower = (txt || '').trim().toLowerCase();
        return lower.length > 0 && lower.length <= 600 && consentRe.test(lower) && recruitRe.test(lower);
    };
    const hasRecruitmentConsent = (container, belongs) => {
        for (const cb of container.querySelectorAll('input[type=checkbox i]')) {
            if (!belongs(cb) || cb.closest(hidden)) continue;
            if (!(shown(cb) || Array.from(cb.labels || []).some(shown))) continue;
            const labels = Array.from(cb.labels || [], l => visibleText(l, 600)).filter(Boolean);
            if (labels.some(isRecruitConsent)) return true;
            if (!labels.length && cb.parentElement && cb.parentElement !== container &&
                cb.parentElement.matches('div,li,p,td,dd,label')) {
                const others = Array.from(cb.parentElement.querySelectorAll(fieldControls))
                    .some(c => c !== cb && shown(c));
                if (!others && isRecruitConsent(visibleText(cb.parentElement, 600))) return true;
            }
        }
        for (const block of container.querySelectorAll('p,small,label,span,div')) {
            if (!belongs(block) || !shown(block) || block.querySelector('form')) continue;
            const found = Array.from(block.querySelectorAll(controls));
            if (found.length > 1 || found.some(c => !c.matches('input[type=checkbox i]'))) continue;
            if (isRecruitConsent(visibleText(block, 600))) return true;
        }
        return false;
    };
    const corroboratedSubmit = f => !disqualified(f) && hasGenericSubmit(f) &&
        hasCandidateContacts(f) && (hasCvUpload(f, c => c.form === f) || hasRecruitmentConsent(f, c => c.form === f));
    const recruitment = f => !f.closest(ancillary) && (explicitSubmit(f) || corroboratedSubmit(f));
    if (form) {
        return recruitment(form) &&
            !Array.from(document.forms).some(other => other !== form && recruitment(other));
    }
    if (Array.from(document.forms).some(recruitment)) return false;
    const mains = Array.from(document.querySelectorAll('main,[role=main]'))
        .filter(m => !m.closest(ancillary) && shown(m));
    const topMains = mains.filter(m => !mains.some(other => other !== m && other.contains(m)));
    if (topMains.length > 1) return false;
    const root = topMains.length === 1 ? topMains[0] : document.body;
    if (!root || !root.contains(el)) return false;
    const belongs = node => root.contains(node) && !node.closest('form') && !node.closest(ancillary);
    if (Array.from(root.querySelectorAll('input[type=password i]')).some(p => belongs(p) && shown(p))) {
        return false;
    }
    if (Array.from(root.querySelectorAll('input[type=search i],[role=searchbox]')).some(s => belongs(s) && shown(s))) {
        return false;
    }
    const searchCue = /(?:^| )(?:search|szukaj|wyszukaj|searchbox)(?: |$)/u;
    if (Array.from(root.querySelectorAll('input:not([type=hidden i],[type=submit i],[type=button i],[type=reset i],[type=image i],[type=checkbox i],[type=radio i],[type=file i])'))
        .some(c => belongs(c) && shown(c) && searchCue.test(pad([
            c.getAttribute('name'), c.id, c.getAttribute('aria-label'), c.getAttribute('placeholder')
        ].filter(Boolean).join(' '))))) {
        return false;
    }
    for (let cur = el; cur && cur !== document.documentElement; cur = cur.parentElement) {
        if (['id', 'name', 'aria-label'].some(attr => negForm.test(pad(cur.getAttribute(attr))))) {
            return false;
        }
        if (cur === root) break;
    }
    const spaStepOnlyRe = /^(?:dalej|next|next step|continue|apply(?: now)?|aplikuj(?: teraz)?|(?:submit|send) (?:your |my |the )?(?:job )?application|wyślij (?:swoją )?aplikację)$/;
    const spaGenericSubmitRe = /^(?:wyślij|send|submit)$/;
    let hasStepOrApply = false;
    let hasSubmit = false;
    for (const b of root.querySelectorAll('button,input[type=submit i],input[type=button i]')) {
        if (!belongs(b) || !shown(b)) continue;
        const visLabel = buttonVisibleLabel(b);
        const ariaLabel = tidy(b.getAttribute('aria-label'));
        if (negButton.test(visLabel) || negButton.test(ariaLabel)) return false;
        if (b.matches(':disabled') || b.closest('[aria-disabled=true i]')) continue;
        if (spaStepOnlyRe.test(visLabel) || spaStepOnlyRe.test(ariaLabel)) hasStepOrApply = true;
        if (spaGenericSubmitRe.test(visLabel) || spaGenericSubmitRe.test(ariaLabel)) hasSubmit = true;
    }
    if (!hasStepOrApply && !hasSubmit) return false;
    const signals = contactSignals(root, belongs);
    const hasCv = hasCvUpload(root, belongs);
    const hasConsent = hasRecruitmentConsent(root, belongs);
    return (signals.hasPair && (hasCv || hasConsent)) ||
        (signals.hasThreeCoreIdentity && hasStepOrApply);
}
"""
