const menu = () => document.querySelector(".menu");
const primary = () => document.getElementById("primary");
function expand(open) {
  menu().setAttribute("aria-expanded", String(open));
  primary().classList.toggle("expanded", open);
}
function closeOutside(event) {
  for (const item of primary().querySelectorAll("details")) {
    if (!item.contains(event.target)) item.open = false;
  }
  if (!primary().contains(event.target) && !menu().contains(event.target)) expand(false);
}
document.addEventListener("click", event => {
  if (menu().contains(event.target)) expand(!primary().classList.contains("expanded"));
  closeOutside(event);
});
document.addEventListener("focusin", closeOutside);
document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  const open = primary().querySelector("details[open]");
  if (open) {
    open.open = false;
    open.querySelector("summary").focus();
  } else if (primary().classList.contains("expanded")) {
    expand(false);
    menu().focus();
  }
});
document.documentElement.classList.add("enhanced");

// Switch a form in memory only. Keep files and edits out of browser storage and URLs.
// Reject changed grants, record versions and form identities before transferring edits.
let switching = false;
function fields(form) {
  return Array.from(form.elements).filter(f => f.name && f.type !== "submit");
}
function translateForm(form, translated) {
  const before = fields(form), after = fields(translated);
  if (before.length !== after.length) throw Error();
  before.forEach((source, i) => {
    const target = after[i];
    if (source.name !== target.name || source.type !== target.type) throw Error();
    if (source.type === "hidden") {
      if (source.name !== "csrfmiddlewaretoken" && source.value !== target.value) throw Error();
    } else if (source.type === "file") {
      target.files = source.files;
    } else if (source.options) {
      const selection = Array.from(source.selectedOptions, o => o.value);
      for (const option of target.options) option.selected = selection.includes(option.value);
      if (target.selectedOptions.length !== selection.length) throw Error();
    } else {
      if (source.type === "radio" || source.type === "checkbox") {
        if (source.value !== target.value) throw Error();
        target.checked = source.checked;
      } else target.value = source.value;
    }
  });
}
document.addEventListener("click", async event => {
  const link = event.target.closest(".switch a[lang],footer a[lang]");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey ||
      link.origin !== location.origin || !document.querySelector("main form")) return;
  event.preventDefault();
  if (switching) return;
  switching = true;
  try {
    const result = await fetch(link.href, {redirect: "error"});
    if (!result.ok) throw Error();
    const next = new DOMParser().parseFromString(await result.text(), "text/html");
    if (next.body.dataset.scope !== document.body.dataset.scope ||
        next.forms.length !== document.forms.length) throw Error();
    Array.from(document.forms).forEach((form, i) => translateForm(form, next.forms[i]));
    history.replaceState(null, "", link.href);
    document.documentElement.lang = next.documentElement.lang;
    document.title = next.title;
    for (const tag of document.querySelectorAll("head meta[name=description],head link[hreflang],head link[rel=canonical]")) tag.remove();
    document.head.append(...next.querySelectorAll("head meta[name=description],head link[hreflang],head link[rel=canonical]"));
    document.body.replaceWith(next.body);
    document.querySelector(".switch a").focus({preventScroll:true});
  } catch {
    const message = document.createElement("p");
    message.role = "alert";
    message.textContent = document.documentElement.lang === "fr" ?
      "Changement de langue impossible. Vérifiez votre connexion et enregistrez vos modifications." :
      "Could not switch languages. Check your connection and save your changes.";
    document.querySelector("main").prepend(message);
  } finally {
    switching = false;
  }
});
