/** Queen Style kiosk — light touch helpers (no framework). */
(function () {
  "use strict";

  function money(n) {
    return (Math.round((n || 0) * 100) / 100).toFixed(2) + "$";
  }

  function num(el) {
    if (!el) {
      return 0;
    }
    var v = parseFloat(el.value);
    return isNaN(v) ? 0 : v;
  }

  // Auto-dismiss flash notices after a few seconds.
  document.querySelectorAll(".qs-alert-ok").forEach(function (el) {
    setTimeout(function () {
      el.style.transition = "opacity 0.4s ease";
      el.style.opacity = "0";
      setTimeout(function () {
        el.remove();
      }, 450);
    }, 3200);
  });

  // Prevent double-submit on big workflow / payment buttons.
  document.querySelectorAll("form.qs-once").forEach(function (form) {
    form.addEventListener("submit", function (ev) {
      var submitter = ev.submitter || form.querySelector("button[type=submit]");
      form.querySelectorAll("button[type=submit]").forEach(function (btn) {
        btn.disabled = true;
      });
      if (submitter) {
        submitter.textContent = submitter.dataset.busy || "Working…";
      }
    });
  });

  // Focus first empty required field on new-order page.
  var firstEmpty = document.querySelector(
    ".qs-form input[required]:not([value]), .qs-form input[required][value='']"
  );
  if (firstEmpty && window.matchMedia("(min-width: 700px)").matches) {
    firstEmpty.focus();
  }

  // -------- Multi-item lines (New Order + Edit order) --------
  var form =
    document.getElementById("qs-kiosk-new-form") ||
    document.getElementById("qs-kiosk-edit-form");
  var feeWrap = document.getElementById("qs-kiosk-fee-wrap");
  var feeInput =
    document.getElementById("qs-kiosk-delivery-fee") ||
    (form && form.querySelector('input[name="delivery_fee"]'));
  var depPct =
    document.getElementById("qs-kiosk-deposit-pct") ||
    (form && form.querySelector('input[name="deposit_percent"]'));
  var depAmt =
    document.getElementById("qs-kiosk-deposit-amt") ||
    (form && form.querySelector('input[name="deposit_amount"]'));
  var depositLock = null; // "pct" | "amt" — which field the user last edited

  function syncBrandField(card) {
    if (!card) {
      return;
    }
    var select = card.querySelector(".qs-brand-select");
    var wrap = card.querySelector(".qs-new-brand");
    var input = card.querySelector(".qs-new-brand-input");
    if (!select || !wrap || !input) {
      return;
    }
    var isNew = select.value === "__new__";
    wrap.hidden = !isNew;
    input.required = isNew;
    if (!isNew) {
      input.value = "";
    } else {
      input.focus();
    }
  }

  function bindBrandSelect(card) {
    var select = card.querySelector(".qs-brand-select");
    if (!select || select.dataset.qsBoundBrand) {
      return;
    }
    select.dataset.qsBoundBrand = "1";
    select.addEventListener("change", function () {
      syncBrandField(card);
    });
    syncBrandField(card);
  }

  function setupItemsEditor(rootId, addBtnId, templateId) {
    var itemsRoot = document.getElementById(rootId);
    var addBtn = document.getElementById(addBtnId);
    var itemTemplate = document.getElementById(templateId);
    if (!itemsRoot) {
      return null;
    }

    function renumberItems() {
      var cards = itemsRoot.querySelectorAll(".qs-item-card");
      cards.forEach(function (card, index) {
        var n = index + 1;
        card.setAttribute("data-qs-item", String(n));
        var label = card.querySelector(".qs-item-num");
        if (label) {
          label.textContent = String(n);
        }
        var removeBtn = card.querySelector(".qs-item-remove");
        if (removeBtn) {
          removeBtn.hidden = cards.length <= 1;
        }
      });
    }

    function bindRemove(card) {
      var removeBtn = card.querySelector(".qs-item-remove");
      if (!removeBtn || removeBtn.dataset.qsBoundRemove) {
        return;
      }
      removeBtn.dataset.qsBoundRemove = "1";
      removeBtn.addEventListener("click", function () {
        var cards = itemsRoot.querySelectorAll(".qs-item-card");
        if (cards.length <= 1) {
          return;
        }
        card.remove();
        renumberItems();
        recalcTotals();
      });
    }

    itemsRoot.querySelectorAll(".qs-item-card").forEach(function (card) {
      bindRemove(card);
      bindBrandSelect(card);
    });
    renumberItems();

    if (addBtn && itemTemplate) {
      addBtn.addEventListener("click", function () {
        var fragment = itemTemplate.content.cloneNode(true);
        itemsRoot.appendChild(fragment);
        var cards = itemsRoot.querySelectorAll(".qs-item-card");
        var card = cards[cards.length - 1];
        bindRemove(card);
        bindBrandSelect(card);
        renumberItems();
        recalcTotals();
        var brand = card.querySelector('select[name="brand_id"]');
        if (brand) {
          brand.focus();
        }
      });
    }
    return itemsRoot;
  }

  var itemsRoot =
    setupItemsEditor("qs-kiosk-items", "qs-kiosk-add-item", "qs-kiosk-item-template") ||
    setupItemsEditor(
      "qs-kiosk-edit-items",
      "qs-kiosk-edit-add-item",
      "qs-kiosk-edit-item-template"
    );

  function deliveryType() {
    var checked = form && form.querySelector('input[name="delivery_type"]:checked');
    return checked ? checked.value : "free";
  }

  function syncDeliveryUi() {
    var paid = deliveryType() === "paid";
    if (feeWrap) {
      feeWrap.hidden = !paid;
    }
  }

  function lineSubtotal() {
    if (!itemsRoot) {
      return 0;
    }
    var total = 0;
    itemsRoot.querySelectorAll(".qs-item-card").forEach(function (card) {
      var qty = num(card.querySelector('input[name="qty"]'));
      var price = num(card.querySelector('input[name="price"]'));
      total += qty * price;
    });
    return total;
  }

  function recalcTotals() {
    if (!form || !document.getElementById("qs-kiosk-totals")) {
      return;
    }
    var subtotal = lineSubtotal();
    var delivery = deliveryType() === "paid" ? Math.max(num(feeInput), 0) : 0;
    var total = subtotal + delivery;

    // Keep % and $ in sync like the backend onchange.
    if (depositLock === "amt") {
      if (depPct) {
        depPct.value = total > 0 ? ((num(depAmt) / total) * 100).toFixed(2) : "0";
      }
    } else {
      // Default / % lock: derive $ from %
      if (depAmt) {
        depAmt.value = ((total * num(depPct)) / 100).toFixed(2);
      }
    }

    var deposit = num(depAmt);
    var due = Math.max(total - deposit, 0);

    var elSub = document.getElementById("qs-tot-subtotal");
    var elDel = document.getElementById("qs-tot-delivery");
    var elTot = document.getElementById("qs-tot-total");
    var elDep = document.getElementById("qs-tot-deposit");
    var elDue = document.getElementById("qs-tot-due");
    if (elSub) elSub.textContent = money(subtotal);
    if (elDel) elDel.textContent = money(delivery);
    if (elTot) elTot.textContent = money(total);
    if (elDep) elDep.textContent = money(deposit);
    if (elDue) elDue.textContent = money(due);
  }

  if (form) {
    form.addEventListener("change", function (ev) {
      var t = ev.target;
      if (t && t.name === "delivery_type") {
        syncDeliveryUi();
        depositLock = depositLock || "pct";
        recalcTotals();
      }
    });
    form.addEventListener("input", function (ev) {
      var t = ev.target;
      if (!t) {
        return;
      }
      if (t.id === "qs-kiosk-deposit-pct") {
        depositLock = "pct";
      } else if (t.id === "qs-kiosk-deposit-amt") {
        depositLock = "amt";
      } else if (t.name === "qty" || t.name === "price" || t.id === "qs-kiosk-delivery-fee") {
        // Keep % as source of truth when lines/fee change (backend behavior).
        if (depositLock !== "amt") {
          depositLock = "pct";
        }
      }
      if (
        t.name === "qty" ||
        t.name === "price" ||
        t.name === "delivery_type" ||
        t.id === "qs-kiosk-delivery-fee" ||
        t.id === "qs-kiosk-deposit-pct" ||
        t.id === "qs-kiosk-deposit-amt"
      ) {
        recalcTotals();
      }
    });
    syncDeliveryUi();
    depositLock = "pct";
    recalcTotals();
  }

  // -------- Order detail: show edit only after Edit order --------
  var editPanel = document.getElementById("qs-kiosk-edit-panel");
  var editOpen = document.getElementById("qs-kiosk-edit-open");
  var editClose = document.getElementById("qs-kiosk-edit-close");
  var editToggleRow = document.getElementById("qs-kiosk-edit-toggle-row");
  function setEditOpen(open) {
    if (!editPanel) {
      return;
    }
    if (open) {
      editPanel.removeAttribute("hidden");
      if (editToggleRow) {
        editToggleRow.setAttribute("hidden", "hidden");
      }
      var first = editPanel.querySelector("input, select");
      if (first) {
        first.focus();
      }
    } else {
      editPanel.setAttribute("hidden", "hidden");
      if (editToggleRow) {
        editToggleRow.removeAttribute("hidden");
      }
    }
  }
  if (editOpen) {
    editOpen.addEventListener("click", function () {
      setEditOpen(true);
    });
  }
  if (editClose) {
    editClose.addEventListener("click", function () {
      setEditOpen(false);
    });
  }
  if (editPanel && !editPanel.hasAttribute("hidden") && editToggleRow) {
    editToggleRow.setAttribute("hidden", "hidden");
  }

  // -------- Order detail: edit deposit % ↔ $ --------
  var editForm = document.getElementById("qs-kiosk-edit-form");
  if (editForm) {
    var editPct = editForm.querySelector('input[name="deposit_percent"]');
    var editAmt = editForm.querySelector('input[name="deposit_amount"]');
    var dueEl = Array.prototype.find.call(
      document.querySelectorAll(".qs-kv .k"),
      function (el) {
        return el.textContent.trim() === "Total";
      }
    );
    var totalText = dueEl && dueEl.nextElementSibling ? dueEl.nextElementSibling.textContent : "";
    var orderTotal = parseFloat(String(totalText).replace(/[^0-9.]/g, "")) || 0;
    var editLock = null;
    function syncEditDeposit() {
      if (!editPct || !editAmt || orderTotal <= 0) {
        return;
      }
      if (editLock === "amt") {
        editPct.value = ((num(editAmt) / orderTotal) * 100).toFixed(2);
      } else {
        editAmt.value = ((orderTotal * num(editPct)) / 100).toFixed(2);
      }
    }
    if (editPct) {
      editPct.addEventListener("input", function () {
        editLock = "pct";
        syncEditDeposit();
      });
    }
    if (editAmt) {
      editAmt.addEventListener("input", function () {
        editLock = "amt";
        syncEditDeposit();
      });
    }
  }

  // -------- Order detail: copy message --------
  var msgType = document.getElementById("qs-kiosk-msg-type");
  var msgText = document.getElementById("qs-kiosk-msg-text");
  var copyBtn = document.getElementById("qs-kiosk-copy-btn");
  var copyStatus = document.getElementById("qs-kiosk-copy-status");
  var scrollCopy = document.getElementById("qs-kiosk-scroll-copy");

  if (scrollCopy) {
    scrollCopy.addEventListener("click", function () {
      var section = document.getElementById("qs-kiosk-copy-section");
      if (section) {
        section.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      if (copyBtn) {
        copyBtn.focus();
      }
    });
  }

  function showCopied() {
    if (!copyStatus) {
      return;
    }
    copyStatus.hidden = false;
    copyStatus.textContent = "Copied.";
    setTimeout(function () {
      copyStatus.hidden = true;
    }, 2000);
  }

  if (msgType && msgText) {
    msgType.addEventListener("change", function () {
      var orderId = msgType.getAttribute("data-order-id");
      var type = msgType.value;
      if (!orderId) {
        return;
      }
      msgText.value = "Loading…";
      fetch("/qs/kiosk/order/" + orderId + "/message?type=" + encodeURIComponent(type), {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      })
        .then(function (r) {
          return r.json();
        })
        .then(function (data) {
          msgText.value = (data && data.text) || "";
        })
        .catch(function () {
          msgText.value = "";
        });
    });
  }

  if (copyBtn && msgText) {
    copyBtn.addEventListener("click", function () {
      var text = msgText.value || "";
      if (!text) {
        return;
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(showCopied).catch(function () {
          fallbackCopy(text);
        });
      } else {
        fallbackCopy(text);
      }
    });
  }

  function fallbackCopy(text) {
    try {
      msgText.removeAttribute("readonly");
      msgText.select();
      document.execCommand("copy");
      msgText.setAttribute("readonly", "readonly");
      showCopied();
    } catch (err) {
      if (copyStatus) {
        copyStatus.hidden = false;
        copyStatus.textContent = "Copy failed — select and copy manually.";
      }
    }
  }

  // -------- Revert balance payment (confirm) --------
  document.querySelectorAll(".qs-revert-pay-form").forEach(function (form) {
    form.addEventListener("submit", function (ev) {
      var all = form.querySelector('input[name="all_balance"]');
      var msg = all
        ? "Revert ALL balance payments on this order?\n\nDeposit stays. You can Mark Paid again."
        : "Revert this balance payment?\n\nDeposit stays. You can Mark Paid again.";
      if (!window.confirm(msg)) {
        ev.preventDefault();
        return false;
      }
      return true;
    });
  });

  // -------- Arrived desk: Payment / Ship details toggle --------
  document.querySelectorAll(".qs-arrived-more-toggle").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var wrap = btn.closest(".qs-arrived-more");
      var panel = wrap && wrap.querySelector(".qs-arrived-more-panel");
      if (!panel) {
        return;
      }
      var open = panel.hasAttribute("hidden");
      if (open) {
        panel.removeAttribute("hidden");
        btn.setAttribute("aria-expanded", "true");
        btn.classList.add("is-open");
      } else {
        panel.setAttribute("hidden", "hidden");
        btn.setAttribute("aria-expanded", "false");
        btn.classList.remove("is-open");
      }
    });
  });

  // -------- Mark Paid — method select + dress lines + confirm --------
  document.querySelectorAll(".qs-mark-paid-form").forEach(function (form) {
    var alertEl = form.querySelector(".qs-wing-alert");
    var amountEl = form.querySelector(".qs-pay-amount") || form.querySelector('input[name="amount"]');
    var methodSel = form.querySelector(".qs-pay-method-select");
    var newWrap = form.querySelector(".qs-new-pay-method");
    var newInput = form.querySelector(".qs-new-pay-method-input");

    var syncAmountFromLines = function () {
      if (!amountEl) {
        return;
      }
      var boxes = form.querySelectorAll('input[name="line_ids"]:checked:not(:disabled)');
      if (!boxes.length) {
        return;
      }
      var sum = 0;
      boxes.forEach(function (box) {
        var due = parseFloat(box.getAttribute("data-due") || "0");
        if (!isNaN(due)) {
          sum += due;
        }
      });
      amountEl.value = sum > 0 ? sum.toFixed(2) : amountEl.value;
    };
    form.querySelectorAll('input[name="line_ids"]').forEach(function (box) {
      box.addEventListener("change", syncAmountFromLines);
    });

    var methodLabel = function () {
      if (!methodSel) {
        return "Cash";
      }
      if (methodSel.value === "__new__") {
        return (newInput && newInput.value.trim()) || "New method";
      }
      return methodSel.value || "Cash";
    };

    var syncMethodUi = function () {
      var isNew = methodSel && methodSel.value === "__new__";
      if (newWrap) {
        newWrap.hidden = !isNew;
      }
      if (newInput) {
        if (isNew) {
          newInput.setAttribute("required", "required");
        } else {
          newInput.removeAttribute("required");
        }
      }
      var needOpen = false;
      if (methodSel && methodSel.selectedOptions && methodSel.selectedOptions[0]) {
        needOpen = methodSel.selectedOptions[0].getAttribute("data-alert") === "1";
      }
      var label = methodLabel().toLowerCase();
      if (label.indexOf("wing") >= 0 || label.indexOf("truemoney") >= 0) {
        needOpen = true;
      }
      if (alertEl) {
        alertEl.hidden = !needOpen;
      }
    };
    if (methodSel) {
      methodSel.addEventListener("change", syncMethodUi);
    }
    syncMethodUi();

    form.addEventListener("submit", function (ev) {
      var amount = amountEl ? amountEl.value : "";
      var label = methodLabel();
      if (methodSel && methodSel.value === "__new__" && (!newInput || !newInput.value.trim())) {
        window.alert("Type the new method name (e.g. ABA 2).");
        ev.preventDefault();
        return false;
      }
      var needOpen = false;
      if (methodSel && methodSel.selectedOptions && methodSel.selectedOptions[0]) {
        needOpen = methodSel.selectedOptions[0].getAttribute("data-alert") === "1";
      }
      var low = label.toLowerCase();
      if (low.indexOf("wing") >= 0 || low.indexOf("truemoney") >= 0) {
        needOpen = true;
      }
      var msg = needOpen
        ? "Open " +
          label +
          " app and confirm the transfer was received.\n\nAmount: " +
          amount +
          "$ · " +
          label +
          "\n\nContinue to Mark Paid?"
        : "Confirm payment?\n\nAmount: " + amount + "$ · " + label;
      if (!window.confirm(msg)) {
        ev.preventDefault();
        return false;
      }
      return true;
    });
  });

  // -------- Arrived desk: copy unpaid nudge --------
  document.querySelectorAll(".qs-copy-nudge").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var text = btn.getAttribute("data-text") || "";
      if (!text) {
        return;
      }
      var done = function () {
        var prev = btn.textContent;
        btn.textContent = "Copied";
        setTimeout(function () {
          btn.textContent = prev;
        }, 1600);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done).catch(function () {
          window.prompt("Copy this text:", text);
        });
      } else {
        window.prompt("Copy this text:", text);
      }
    });
  });

  // -------- Vendor payment new: live VND + USD totals --------
  (function setupVendorPaymentTotals() {
    var form = document.getElementById("qs-kiosk-vendor-new-form");
    if (!form || !document.getElementById("qs-kiosk-vp-totals")) {
      return;
    }

    function fmtVnd(n) {
      return Math.round(n || 0).toLocaleString("en-US") + "₫";
    }
    function fmtUsd(n) {
      return (Math.round((n || 0) * 100) / 100).toFixed(2) + "$";
    }
    function val(name) {
      var el = form.querySelector('[name="' + name + '"]');
      if (!el) {
        return 0;
      }
      if (el.type === "radio") {
        var checked = form.querySelector('[name="' + name + '"]:checked');
        return checked ? checked.value : "";
      }
      var v = parseFloat(el.value);
      return isNaN(v) ? 0 : v;
    }

    function recalc() {
      var goods = 0;
      var sell = 0;
      form.querySelectorAll(".qs-item-card").forEach(function (card) {
        var include = card.querySelector('input[name="include"]');
        var costEl = card.querySelector('input[name="cost_vnd"]');
        if (include && !include.checked) {
          return;
        }
        var c = parseFloat(costEl && costEl.value);
        if (!isNaN(c) && c > 0) {
          goods += c;
        }
        var s = parseFloat(card.getAttribute("data-sell") || "0");
        if (!isNaN(s) && s > 0) {
          sell += s;
        }
      });

      var dtype =
        (form.querySelector('input[name="discount_type"]:checked') || {}).value ||
        "amount";
      var discount = 0;
      if (dtype === "percent") {
        var pct = Math.max(Math.min(val("discount_percent"), 100), 0);
        discount = Math.min(Math.round((goods * pct) / 100), goods);
      } else {
        discount = Math.min(Math.max(val("amount_discount"), 0), goods);
      }
      var shipping = Math.max(val("amount_shipping"), 0);
      var fee = Math.max(val("amount_fee"), 0);
      var rate = Math.max(val("exchange_rate"), 1);
      var net = goods - discount + shipping;
      var goodsUsd = net / rate;
      var totalUsd = goodsUsd + fee;
      var profit = sell - totalUsd;
      var margin = sell > 0 ? (profit / sell) * 100 : 0;

      var map = {
        "qs-vp-goods": fmtVnd(goods),
        "qs-vp-discount": fmtVnd(discount),
        "qs-vp-shipping": fmtVnd(shipping),
        "qs-vp-net": fmtVnd(net),
        "qs-vp-goods-usd": fmtUsd(goodsUsd),
        "qs-vp-fee": fmtUsd(fee),
        "qs-vp-total-usd": fmtUsd(totalUsd),
        "qs-vp-sell": fmtUsd(sell),
        "qs-vp-profit": fmtUsd(profit) + " · " + margin.toFixed(1) + "%",
      };
      Object.keys(map).forEach(function (id) {
        var el = document.getElementById(id);
        if (el) {
          el.textContent = map[id];
          if (id === "qs-vp-profit") {
            el.style.color = profit >= 0 ? "" : "#c0392b";
          }
        }
      });
    }

    form.addEventListener("input", recalc);
    form.addEventListener("change", recalc);
    recalc();
  })();

  // Return / change-size panel — type chips + matching block
  (function () {
    var form = document.getElementById("qs-return-case-form");
    if (!form) {
      return;
    }
    var typeInput = form.querySelector("#qs-return-type");
    var chips = form.querySelectorAll(".qs-return-type[data-type]");
    var blocks = form.querySelectorAll(".qs-return-block");

    function sync(t) {
      t = t || (typeInput && typeInput.value) || "change_size";
      if (typeInput) {
        typeInput.value = t;
      }
      chips.forEach(function (btn) {
        var on = btn.getAttribute("data-type") === t;
        btn.classList.toggle("on", on);
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
      blocks.forEach(function (b) {
        var show = b.getAttribute("data-for") === t;
        b.hidden = !show;
        b.querySelectorAll("input,select,textarea").forEach(function (el) {
          if (show) {
            el.removeAttribute("disabled");
          } else {
            el.setAttribute("disabled", "disabled");
          }
        });
      });
    }
    chips.forEach(function (btn) {
      btn.addEventListener("click", function () {
        sync(btn.getAttribute("data-type"));
      });
    });
    sync();
  })();

  // Delivery staff pay chips (default 2$ · optional 3$ / 4$ / other)
  document.querySelectorAll("[data-qs-staff-pay]").forEach(function (wrap) {
    var hidden = wrap.querySelector(".qs-staff-pay-value");
    var other = wrap.querySelector(".qs-staff-pay-other");
    var chips = wrap.querySelectorAll(".qs-del-pay-chip[data-pay]");

    function setPay(val, fromOther) {
      var n = parseFloat(val);
      if (isNaN(n) || n < 0) {
        n = 2;
      }
      if (n > 50) {
        n = 50;
      }
      n = Math.round(n * 100) / 100;
      if (hidden) {
        hidden.value = String(n);
      }
      chips.forEach(function (btn) {
        var on = !fromOther && Math.abs(parseFloat(btn.getAttribute("data-pay")) - n) < 0.001;
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        btn.classList.toggle("on", on);
      });
      if (other && !fromOther) {
        var isPreset = [2, 3, 4].some(function (p) {
          return Math.abs(p - n) < 0.001;
        });
        if (isPreset) {
          other.value = "";
        }
      }
    }

    chips.forEach(function (btn) {
      btn.addEventListener("click", function () {
        setPay(btn.getAttribute("data-pay"), false);
      });
    });
    if (other) {
      other.addEventListener("input", function () {
        if (other.value !== "") {
          setPay(other.value, true);
          chips.forEach(function (btn) {
            btn.setAttribute("aria-pressed", "false");
            btn.classList.toggle("on", false);
          });
        }
      });
    }
    if (hidden) {
      setPay(hidden.value || "2", other && other.value !== "");
    }
  });

  // Date dropdown + custom from/to (Orders / Vendor / Expense / Search)
  (function () {
    function ymd(d) {
      return (
        d.getFullYear() +
        "-" +
        String(d.getMonth() + 1).padStart(2, "0") +
        "-" +
        String(d.getDate()).padStart(2, "0")
      );
    }

    document.querySelectorAll("form.qs-date-bar").forEach(function (form) {
      var select = form.querySelector(".qs-date-select");
      var range = form.querySelector(".qs-date-range");
      var fromEl = form.querySelector(".qs-date-from");
      var toEl = form.querySelector(".qs-date-to");
      var status = form.getAttribute("data-status") || "";
      var base = form.getAttribute("data-base") || "";

      function ensureDates() {
        var today = ymd(new Date());
        if (fromEl && !fromEl.value) {
          fromEl.value = today;
        }
        if (toEl && !toEl.value) {
          toEl.value = fromEl && fromEl.value ? fromEl.value : today;
        }
      }

      if (fromEl && toEl) {
        fromEl.addEventListener("change", function () {
          if (toEl.value && fromEl.value > toEl.value) {
            toEl.value = fromEl.value;
          }
        });
        toEl.addEventListener("change", function () {
          if (fromEl.value && toEl.value < fromEl.value) {
            fromEl.value = toEl.value;
          }
        });
      }

      if (!select) {
        return;
      }

      select.addEventListener("change", function () {
        var p = select.value || "today";
        if (p === "custom") {
          if (range) {
            range.hidden = false;
          }
          ensureDates();
          form.action = status
            ? base + "/" + encodeURIComponent(status)
            : base.indexOf("/search") >= 0
              ? base
              : base + "/custom";
          return;
        }
        if (range) {
          range.hidden = true;
        }
        if (base.indexOf("/search") >= 0) {
          var url = base + "?period=" + encodeURIComponent(p);
          var qHidden = form.querySelector('input[name="q"]');
          if (qHidden && qHidden.value) {
            url += "&q=" + encodeURIComponent(qHidden.value);
          }
          window.location.href = url;
          return;
        }
        if (status) {
          window.location.href =
            base +
            "/" +
            encodeURIComponent(status) +
            "?period=" +
            encodeURIComponent(p);
        } else {
          window.location.href = base + "/" + encodeURIComponent(p);
        }
      });
    });
  })();

  // Expense: hide exchange rate for USD and Khai Nam shipping
  (function () {
    var cat = document.getElementById("qs-kiosk-exp-category");
    var cur = document.getElementById("qs-kiosk-exp-currency");
    var wrap = document.getElementById("qs-kiosk-exp-rate-wrap");
    if (!cat || !cur || !wrap) {
      return;
    }
    function syncRate() {
      var shippingId = String(cat.getAttribute("data-shipping-id") || "");
      var isShipping = shippingId && String(cat.value) === shippingId;
      var isUsd = String(cur.value || "").toUpperCase() === "USD";
      wrap.hidden = isShipping || isUsd;
    }
    cat.addEventListener("change", syncRate);
    cur.addEventListener("change", syncRate);
    syncRate();
  })();
})();
