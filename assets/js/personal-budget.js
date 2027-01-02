(() => {
  "use strict";
  const budget = document.querySelector("[data-budget]");
  if (!budget) return;
  const fields = Array.from(budget.querySelectorAll("[data-amount]"));
  const format = new Intl.NumberFormat(document.documentElement.lang || "en", { maximumFractionDigits: 2 });

  // Count hundredths, so a reimbursement of 0.30 exactly offsets 0.10 + 0.20.
  function amount(input) {
    const raw = input.trim().normalize("NFKC");
    if (!raw) return null;
    if (!/^(?:\d{1,9}(?:[.,]\d{0,2})?|[.,]\d{1,2})$/.test(raw)) return NaN;
    const [whole, fraction = ""] = raw.split(/[.,]/);
    return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
  }

  function calculate() {
    let total = 0, support = 0, complete = true, anyCost = false, invalid = false;
    for (const field of fields) {
      const value = amount(field.value);
      const error = Number.isNaN(value);
      field.setAttribute("aria-invalid", String(error));
      if (error) invalid = true;
      else if (field.dataset.amount === "support") support = value ?? 0;
      else if (value === null) complete = false;
      else {
        total += value;
        anyCost = true;
      }
    }
    budget.querySelector("#budget-error").hidden = !invalid;
    budget.querySelector("[data-incomplete]").hidden = complete || invalid;
    budget.querySelector("[data-surplus]").hidden = invalid || !complete || support <= total;
    budget.querySelector("[data-partial]").hidden = complete;
    budget.querySelector("[data-full]").hidden = !complete;
    budget.querySelector("[data-total]").textContent = invalid || !anyCost ? "—" : format.format(total / 100);
    budget.querySelector("[data-net]").textContent = invalid || !complete ? "—" :
      format.format(Math.max(0, total - support) / 100);
  }

  budget.addEventListener("input", calculate);
  budget.querySelector("[data-clear]").addEventListener("click", () => {
    for (const field of fields) field.value = "";
    calculate();
    fields[0].focus();
  });
  calculate();
  budget.hidden = false;
})();
