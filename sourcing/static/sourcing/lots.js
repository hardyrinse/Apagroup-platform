const add = document.querySelector("[data-add-lot]");
const total = document.querySelector("#id_form-TOTAL_FORMS");
const maximum = Number(document.querySelector("#id_form-MAX_NUM_FORMS").value);
const row = document.querySelector("#empty-lot");
add.hidden = Number(total.value) >= maximum;
add.addEventListener("click", () => {
  if (Number(total.value) >= maximum) return;
  const fields = row.content.cloneNode(true);
  for (const input of fields.querySelectorAll("[id], [name], [for]")) {
    for (const attr of ["id", "name", "for"]) {
      if (input.hasAttribute(attr)) {
        input.setAttribute(attr, input.getAttribute(attr).replaceAll("__prefix__", total.value));
      }
    }
  }
  const next = fields.querySelector("input");
  add.before(fields);
  total.value = Number(total.value) + 1;
  add.hidden = Number(total.value) >= maximum;
  next.focus();
});
