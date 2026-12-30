// Runs inside an application page. Finds the form and describes its fields, without changing them.
// Everything it returns comes from a website, so the caller treats it as untrusted text.
() => {
  const MARK = "data-jobpilot";
  const clean = (text) => (text || "").replace(/\s+/g, " ").trim();
  const everything = (root, out = []) => {
    for (const el of root.querySelectorAll("*")) {
      out.push(el);
      if (el.shadowRoot) everything(el.shadowRoot, out);
    }
    return out;
  };
  const parent = (el) => el.parentElement || el.getRootNode().host || null;
  const closest = (el, selector) => {
    for (let at = el; at; at = parent(at)) if (at.matches(selector)) return at;
    return null;
  };
  const visible = (el) => {
    const box = el.getBoundingClientRect();
    if (box.width < 2 || box.height < 2) return false;
    if (box.right < 0 || box.left > innerWidth + 50) return false; // moved off the screen: a trap for bots
    for (let at = el; at; at = parent(at)) {
      const style = getComputedStyle(at);
      if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") return false;
    }
    return true;
  };
  const textOf = (el) => {
    // Visible text, without the texts of controls inside.
    const walk = (node) => {
      if (node.nodeType === 3) return node.textContent;
      if (node.nodeType !== 1 || /^(SELECT|TEXTAREA|SCRIPT|STYLE|SVG|BUTTON)$/i.test(node.tagName)) return " ";
      if (getComputedStyle(node).display === "none") return " ";
      const inner = [...(node.shadowRoot || node).childNodes].map(walk).join("");
      return /^(P|DIV|LI|BR|LABEL|LEGEND)$/.test(node.tagName) ? ` ${inner} ` : inner;
    };
    return clean(walk(el));
  };
  const byIds = (el, ids) =>
    clean((ids || "").split(/\s+/).map((id) => {
      const found = id && el.getRootNode().getElementById?.(id);
      return found ? textOf(found) : "";
    }).join(" "));
  const ownLabel = (el) =>
    byIds(el, el.getAttribute("aria-labelledby")) ||
    clean([...(el.labels || [])].map(textOf).join(" ")) ||
    clean(el.getAttribute("aria-label"));

  const all = everything(document);
  const controls = all.filter((el) => /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) || el.matches('[contenteditable="true"], button[role=combobox], div[role=combobox]'));
  const isChoice = (el) => el.tagName === "INPUT" && /^(radio|checkbox)$/.test(el.type);
  // Radio buttons and file inputs are often hidden behind something nicer, which then is visible.
  const shown = (el) => {
    if (visible(el)) return true;
    if (isChoice(el)) return [...(el.labels || [])].some(visible) || (el.parentElement && visible(el.parentElement));
    if (el.type === "file") {
      for (let at = parent(el), i = 0; at && i < 4; at = parent(at), i++) if (visible(at)) return true;
    }
    return false;
  };
  const usable = controls.filter(
    (el) =>
      !el.disabled &&
      !(el.readOnly && el.getAttribute("role") !== "combobox") &&
      !/^(hidden|submit|button|image|reset|search)$/.test(el.type || "") &&
      !(el.getAttribute("aria-hidden") === "true" && !isChoice(el) && el.type !== "file") &&
      !closest(el, 'nav, header, footer, [role=search], [id*="cookie" i], [class*="cookie" i], [id*="onetrust" i]') &&
      shown(el),
  );
  // Two buttons, Yes and No, that act as one question.
  const buttons = all.filter((el) => el.tagName === "BUTTON" && visible(el));
  const pairs = [...new Set(buttons.map((b) => b.parentElement))].filter((box) => {
    const inside = box ? [...box.children].filter((c) => c.tagName === "BUTTON") : [];
    return inside.length === 2 && inside.map((b) => clean(b.textContent).toLowerCase()).sort().join() === "no,yes";
  });

  // The application is the form that asks for the most; newsletter and search forms ask for little.
  const groups = new Map();
  for (const el of [...usable, ...pairs]) {
    const form = closest(el, "form");
    if (!groups.has(form)) groups.set(form, []);
    groups.get(form).push(el);
  }
  let scope = null, best = -1;
  for (const [form, items] of groups) {
    const score = items.length + 6 * items.filter((e) => e.type === "file").length +
      3 * items.filter((e) => e.type === "email" || /e-?mail/i.test(e.name || e.id || "")).length;
    if (score > best) [scope, best] = [form, score];
  }
  // A yes/no pair may keep its answer in a hidden box next to it.
  const mine = (groups.get(scope) || []).filter(
    (el) => !(isChoice(el) && !visible(el) && pairs.some((p) => p === el.parentElement || p === el.parentElement?.parentElement)),
  );

  all.forEach((el) => el.removeAttribute(MARK));
  let count = 0;
  const mark = (el) => {
    if (!el.hasAttribute(MARK)) el.setAttribute(MARK, String(++count));
    return Number(el.getAttribute(MARK));
  };
  const optionLabel = (el) => ownLabel(el) || textOf(el.parentElement) || clean(el.value);

  // Boxes that belong to one question.
  const groupOf = (el) => {
    const boxOf = (o) => closest(o, "fieldset, [role=group]");
    const box = boxOf(el);
    const same = mine.filter((o) => isChoice(o) && o.type === el.type && el.name && o.name === el.name && boxOf(o) === box);
    if (el.type === "radio") return same.length ? same : [el];
    if (box) {
      const inside = mine.filter((o) => o.type === el.type && boxOf(o) === box);
      const heading = [...box.querySelectorAll("legend, label")].some((l) => textOf(l) && !inside.some((o) => o === l.control || contains(l, o)));
      if (inside.length > 1 && (heading || box.getAttribute("aria-labelledby") || box.getAttribute("aria-label"))) return inside;
    }
    return same.length > 1 ? same : [el];
  };
  const contains = (box, el) => {
    for (let at = el; at; at = parent(at)) if (at === box) return true;
    return false;
  };
  // The question that a container asks, found by walking up until some text is not an answer.
  const question = (members) => {
    const first = members[0];
    const labelled = closest(first, "[role=radiogroup], [role=group], fieldset");
    if (labelled && members.every((m) => contains(labelled, m))) {
      const named = byIds(labelled, labelled.getAttribute("aria-labelledby")) || clean(labelled.getAttribute("aria-label"));
      if (named) return named;
      const legend = labelled.querySelector("legend");
      if (legend && textOf(legend)) return textOf(legend);
    }
    const options = members.map((m) => (isChoice(m) ? optionLabel(m) : ""));
    for (let at = parent(first), i = 0; at && i < 9; at = parent(at), i++) {
      if (!members.every((m) => contains(at, m))) continue;
      const others = mine.filter((m) => !members.includes(m) && contains(at, m));
      if (others.length) break;
      const label = [...at.querySelectorAll("legend, label, [class*=label i], [class*=question i] > *, h3, h4, h5, p")].find((el) => {
        const text = textOf(el);
        return text && !options.includes(text) && !members.some((m) => contains(el, m)) && !options.some((o) => o && text.startsWith(o) && options.length > 1 && text.length < o.length + 3);
      });
      if (label) return textOf(label);
      let text = textOf(at);
      for (const option of options) text = clean(text.replace(option, " "));
      if (text.length > 2) return text.slice(0, 500);
    }
    return "";
  };
  const REQUIRED = /[*✱＊]|\((required|erforderlich)\)/i;
  const around = (el) => closest(el, "[class*=field i], [class*=question i], fieldset") || parent(el);
  const container = (el) => {
    // The part of the page that belongs to this field alone.
    let box = el;
    for (let at = parent(el); at; at = parent(at)) {
      if (mine.some((o) => o !== el && contains(at, o)) || at.tagName === "FORM" || at.tagName === "BODY") break;
      box = at;
    }
    return box;
  };
  const describe = (raw, first, extra) => {
    const label = clean(raw.replace(/[*✱＊]/g, " ").replace(/\((required|erforderlich)\)/gi, " "));
    const box = container(first);
    const marker = box !== first && box.querySelector?.("[class*=required i], [class*=mandatory i]");
    return {
      label: label.slice(0, 1000),
      help: byIds(first, first.getAttribute("aria-describedby")).slice(0, 1000) || null,
      required:
        !!first.required || first.getAttribute("aria-required") === "true" || REQUIRED.test(raw) ||
        closest(first, "[role=radiogroup], [role=group], fieldset")?.getAttribute("aria-required") === "true" ||
        !!(marker && visible(marker)),
      maxLength: first.maxLength > 0 ? first.maxLength : null,
      name: clean(first.name || first.id).slice(0, 200),
      placeholder: clean(first.placeholder || first.getAttribute("placeholder")).slice(0, 300),
      ...extra,
    };
  };
  const invalid = (el) => el.getAttribute("aria-invalid") === "true";

  const fields = [];
  const done = new Set();
  let password = false;
  const codes = [];
  for (const el of mine) {
    if (done.has(el)) continue;
    done.add(el);
    if (pairs.includes(el)) {
      const [a, b] = [...el.children].filter((c) => c.tagName === "BUTTON");
      const on = (x, y) =>
        x.getAttribute("aria-pressed") === "true" || x.getAttribute("aria-checked") === "true" ||
        (/active|selected|checked/i.test(x.className) && !/active|selected|checked/i.test(y.className));
      fields.push(describe(question([el]), el, {
        kind: "select", widget: "buttons",
        options: [a, b].map((x) => ({ mark: mark(x), label: clean(x.textContent) })),
        value: on(a, b) ? clean(a.textContent) : on(b, a) ? clean(b.textContent) : null,
      }));
      continue;
    }
    if (isChoice(el)) {
      const members = groupOf(el);
      members.forEach((m) => done.add(m));
      const options = members.map((m) => ({ mark: mark(m), label: optionLabel(m).slice(0, 500) }));
      const chosen = members.filter((m) => m.checked).map((m) => optionLabel(m).slice(0, 500));
      if (el.type === "checkbox" && members.length === 1) {
        const text = optionLabel(el);
        const asked = question(members);
        const label = /^(yes|no|i agree|agree|confirm(ed)?|on|ja|nein|true|1|)$/i.test(text) && asked ? `${asked} ${text}` : text || asked;
        fields.push(describe(label, el, { kind: "checkbox", widget: "box", mark: mark(el), value: el.checked, options: [] }));
      } else {
        fields.push(describe(question(members), el, {
          kind: el.type === "radio" ? "select" : "multi", widget: "boxes", options,
          value: el.type === "radio" ? chosen[0] || null : chosen,
        }));
      }
      continue;
    }
    if (el.type === "password") { password = true; continue; }
    if (el.autocomplete === "one-time-code" || /security[-_]?(input|code)|verification[-_]?code/i.test(`${el.id} ${el.name}`) ||
        /^(enter )?(the |your )?(security|verification|one[- ]time) (pass)?code/i.test(ownLabel(el))) {
      codes.push(mark(el));
      continue;
    }
    const own = ownLabel(el);
    // "Attach" and the like name the button, not what is asked for.
    const vague = el.type === "file" && /^(attach|upload|choose|browse|select|add|drag)\b/i.test(own);
    if (el.type === "file" && /autofill|parse|quick apply|easy apply/i.test(`${own} ${question([el])}`)) continue;
    const label = (vague ? question([el]) : own) || own || question([el]) || clean(el.placeholder) || clean(el.name);
    const base = { mark: mark(el), options: [] };
    if (el.tagName === "SELECT") {
      const options = [...el.options].filter((o) => o.value !== "" && !o.disabled).map((o) => clean(o.textContent));
      const chosen = [...el.selectedOptions].filter((o) => o.value !== "").map((o) => clean(o.textContent));
      fields.push(describe(label, el, {
        ...base, kind: el.multiple ? "multi" : "select", widget: "native",
        options: options.map((text) => ({ mark: null, label: text })),
        value: el.multiple ? chosen : chosen[0] || null,
      }));
    } else if (el.type === "file") {
      const box = container(el);
      fields.push(describe(label, el, {
        ...base, kind: "file", widget: "file", accept: el.accept || null,
        value: [...(el.files || [])].map((f) => f.name).join() || (box === el ? "" : textOf(box)),
      }));
    } else if (el.getAttribute("role") === "combobox" || /listbox/.test(el.getAttribute("aria-haspopup") || "")) {
      const box = container(el);
      const chosen = [...box.querySelectorAll('[class*="single-value" i], [class*="singleValue" i], [class*="multi-value__label" i], [class*="multiValue" i] > :first-child')].map((x) => clean(x.textContent));
      const many = !!box.querySelector('[class*="is-multi" i]') || el.getAttribute("aria-multiselectable") === "true";
      const typed = el.tagName === "INPUT" ? clean(el.value) : /^(select|choose|please|$)/i.test(textOf(el)) ? "" : clean(el.textContent);
      fields.push(describe(label, el, { ...base, kind: many ? "multi" : "select", widget: "combo", value: many ? chosen : chosen[0] || typed || null }));
    } else {
      const types = { email: "email", tel: "phone", url: "url", number: "number", date: "date" };
      const kind = el.tagName === "TEXTAREA" || el.isContentEditable ? "textarea" : types[el.type] || (/dd.?mm|mm.?dd|yyyy/i.test(el.placeholder || "") ? "date" : "text");
      fields.push(describe(label, el, {
        ...base, kind, widget: el.type === "date" ? "date" : "text", value: el.isContentEditable ? clean(el.textContent) : el.value,
      }));
    }
    const last = fields[fields.length - 1];
    if (invalid(el)) last.invalid = true;
  }

  // The buttons that end this page.
  const inScope = (b) => (scope ? closest(b, "form") === scope || b.getAttribute("form") === scope.id && scope.id : !closest(b, "nav, header, footer"));
  const labelled = [...buttons, ...all.filter((el) => el.tagName === "INPUT" && el.type === "submit" && visible(el))]
    .filter((b) => mine.length && inScope(b) && !pairs.includes(b.parentElement))
    .map((el) => ({ el, text: clean(el.textContent || el.value || el.getAttribute("aria-label")).toLowerCase() }));
  const NEXT = /^(next|next step|next page|continue|save (and|&) continue|save (and|&) next|proceed|weiter)\b/;
  const SUBMIT = /^(submit|apply|send|finish|complete application|bewerbung|absenden|jetzt bewerben|senden)\b/;
  const OTHER = /linkedin|indeed|seek|google|autofill|upload|attach|dropbox|drive/;
  const pick = (rule) => labelled.filter((b) => rule.test(b.text) && !OTHER.test(b.text)).pop();
  const next = pick(NEXT);
  let submit = pick(SUBMIT);
  if (!next && !submit) submit = labelled.filter((b) => b.el.type === "submit" && b.el.closest("form") && !OTHER.test(b.text)).pop();

  // Checks for automated visitors. They are recognised to stop for the user, never to get around them.
  const CHECK = /recaptcha|hcaptcha|turnstile|challenges\.cloudflare|arkoselabs|funcaptcha|geetest|captcha-delivery|datadome/i;
  const checks = all.filter((el) =>
    (/^(IFRAME|SCRIPT)$/.test(el.tagName) && CHECK.test(el.src || "")) ||
    el.matches('.g-recaptcha, .h-captcha, .cf-turnstile, .grecaptcha-badge, [name="h-captcha-response"], [name="g-recaptcha-response"], [id*="captcha" i]'));
  const challenge = all.some((el) => {
    if (el.tagName !== "IFRAME" || !CHECK.test(`${el.src} ${el.title}`) || !visible(el)) return false;
    const box = el.getBoundingClientRect();
    return box.width >= 250 && box.height >= 250;
  });
  const alerts = all.filter((el) => el.matches('[role=alert], [aria-live=assertive], [class*="error" i]') && visible(el))
    .map(textOf).filter((t) => t && t.length < 400);
  return {
    score: mine.length ? best : 0,
    fields,
    next: next && !submit ? mark(next.el) : null,
    submit: submit ? mark(submit.el) : null,
    password, codes, challenge,
    protected: checks.length > 0,
    alerts: [...new Set(alerts)].slice(0, 5),
  };
}
