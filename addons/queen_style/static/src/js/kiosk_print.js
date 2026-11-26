/** Queen Style kiosk — WiFi + Bluetooth ESC/POS (Android Chrome / desktop).
 *  iPhone Safari has no Web Bluetooth — falls back to WiFi / AirPrint. */
(function () {
  "use strict";

  var BT_SERVICES = [
    "000018f0-0000-1000-8000-00805f9b34fb",
    "0000ff00-0000-1000-8000-00805f9b34fb",
    "0000ffe0-0000-1000-8000-00805f9b34fb",
    "0000ff10-0000-1000-8000-00805f9b34fb",
    "00001101-0000-1000-8000-00805f9b34fb",
    "49535343-fe7d-4ae5-8fa9-9fafd205e455",
    "e7810a71-73ae-499d-8c15-faa9aef0c3f2",
    "0000ae30-0000-1000-8000-00805f9b34fb",
    "0000af30-0000-1000-8000-00805f9b34fb",
  ];

  function isIOS() {
    var ua = navigator.userAgent || "";
    return /iPad|iPhone|iPod/.test(ua) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  }

  function isAndroid() {
    return /Android/i.test(navigator.userAgent || "");
  }

  function canWebBluetooth() {
    return !!(navigator.bluetooth && navigator.bluetooth.requestDevice) && !isIOS();
  }

  function toast(msg, isError) {
    var el = document.getElementById("qs-print-toast");
    if (!el) {
      window.alert(msg);
      return;
    }
    el.hidden = false;
    el.textContent = msg;
    el.className = "qs-alert " + (isError ? "qs-alert-error" : "qs-alert-ok");
    clearTimeout(el._t);
    el._t = setTimeout(function () {
      el.hidden = true;
    }, 5000);
  }

  function rpc(url, params) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        method: "call",
        params: params || {},
        id: Date.now(),
      }),
    })
      .then(function (r) {
        return r.json();
      })
      .then(function (payload) {
        if (payload.error) {
          throw new Error(
            (payload.error.data && payload.error.data.message) ||
              payload.error.message ||
              "Request failed"
          );
        }
        return payload.result || {};
      });
  }

  function b64ToBytes(b64) {
    var bin = atob(b64);
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) {
      bytes[i] = bin.charCodeAt(i);
    }
    return bytes;
  }

  function setBusy(btn, busy, label) {
    if (!btn) {
      return;
    }
    btn.disabled = !!busy;
    if (busy) {
      btn.dataset._label = btn.textContent;
      btn.textContent = label || "Printing…";
    } else if (btn.dataset._label) {
      btn.textContent = btn.dataset._label;
    }
  }

  function printWifi(orderId, btn) {
    setBusy(btn, true);
    return rpc("/qs/kiosk/order/" + orderId + "/print/wifi", {})
      .then(function (res) {
        setBusy(btn, false);
        if (res.ok) {
          toast(res.message || "Printed (WiFi).");
          return true;
        }
        toast(res.error || "Print failed.", true);
        return false;
      })
      .catch(function (err) {
        setBusy(btn, false);
        toast(err.message || String(err), true);
        return false;
      });
  }

  function printDelivery(orderId, btn) {
    setBusy(btn, true, "Printing delivery…");
    return rpc("/qs/kiosk/order/" + orderId + "/print/delivery", {})
      .then(function (res) {
        setBusy(btn, false);
        if (res.ok) {
          toast(res.message || "Delivery note printed.");
          return true;
        }
        toast(res.error || "Print failed.", true);
        return false;
      })
      .catch(function (err) {
        setBusy(btn, false);
        toast(err.message || String(err), true);
        return false;
      });
  }

  function openAirPrint(orderId) {
    // iPhone: open PDF so user can AirPrint (or share to printer app)
    window.open("/queen_style/report/preview/receipt/" + orderId, "_blank");
    toast("iPhone: use Share → Print (AirPrint), or Print WiFi if printer has IP.");
  }

  function findWritableCharacteristic(server) {
    return server.getPrimaryServices().then(function (services) {
      var chain = Promise.resolve(null);
      services.forEach(function (service) {
        chain = chain.then(function (found) {
          if (found) {
            return found;
          }
          return service
            .getCharacteristics()
            .then(function (chars) {
              var prefer = null;
              for (var i = 0; i < chars.length; i++) {
                var c = chars[i];
                var props = c.properties || {};
                if (props.writeWithoutResponse) {
                  return c;
                }
                if (props.write && !prefer) {
                  prefer = c;
                }
              }
              return prefer;
            })
            .catch(function () {
              return null;
            });
        });
      });
      return chain;
    });
  }

  function writeChunks(characteristic, bytes) {
    // Android BLE MTU is often ~20–180; keep chunks small for reliability
    var chunk = isAndroid() ? 20 : 100;
    var i = 0;
    var useWor =
      characteristic.properties.writeWithoutResponse &&
      typeof characteristic.writeValueWithoutResponse === "function";

    function next() {
      if (i >= bytes.length) {
        return Promise.resolve();
      }
      var slice = bytes.slice(i, i + chunk);
      i += chunk;
      var p = useWor
        ? characteristic.writeValueWithoutResponse(slice)
        : characteristic.writeValue(slice);
      // Small delay helps many Chinese ESC/POS BT printers on Android
      return p.then(function () {
        return new Promise(function (resolve) {
          setTimeout(resolve, isAndroid() ? 20 : 5);
        }).then(next);
      });
    }
    return next();
  }

  function printBluetoothNative(orderId, btn) {
    setBusy(btn, true, "Connect…");
    rpc("/qs/kiosk/order/" + orderId + "/print/escpos", {})
      .then(function (res) {
        if (!res.ok) {
          throw new Error(res.error || "Could not build receipt.");
        }
        var bytes = b64ToBytes(res.data_base64);
        var filters = [];
        if (res.bt_name_hint) {
          filters.push({ namePrefix: res.bt_name_hint.slice(0, 10) });
        }
        var opts = {
          optionalServices: BT_SERVICES,
        };
        // acceptAllDevices requires no filters
        if (filters.length) {
          opts.filters = filters;
          opts.optionalServices = BT_SERVICES;
        } else {
          opts.acceptAllDevices = true;
        }
        return navigator.bluetooth.requestDevice(opts).then(function (device) {
          setBusy(btn, true, "Printing…");
          var gatt = device.gatt;
          return (gatt.connected ? Promise.resolve(gatt) : gatt.connect()).then(
            function (server) {
              return findWritableCharacteristic(server).then(function (ch) {
                if (!ch) {
                  throw new Error(
                    "Printer connected but no writable Bluetooth characteristic. Try WiFi print."
                  );
                }
                return writeChunks(ch, bytes);
              });
            }
          );
        });
      })
      .then(function () {
        setBusy(btn, false);
        toast("Printed (Bluetooth).");
      })
      .catch(function (err) {
        setBusy(btn, false);
        if (err && err.name === "NotFoundError") {
          toast("No printer selected.", true);
          return;
        }
        toast((err && err.message) || String(err), true);
      });
  }

  function printBluetooth(orderId, btn) {
    // iPhone / iPad: Apple blocks Web Bluetooth in every browser
    if (isIOS()) {
      toast("iPhone cannot use Bluetooth in the browser. Trying WiFi…");
      printWifi(orderId, btn).then(function (ok) {
        if (!ok) {
          openAirPrint(orderId);
        }
      });
      return;
    }
    if (!canWebBluetooth()) {
      toast("This browser has no Bluetooth. Use Print WiFi, or Chrome on Android.", true);
      return;
    }
    printBluetoothNative(orderId, btn);
  }

  function updateHints() {
    var hint = document.getElementById("qs-print-hint");
    var bt = document.getElementById("qs-print-bluetooth");
    var showBt = !!(bt || (hint && hint.getAttribute("data-show-bt") === "1"));
    if (hint) {
      if (!showBt) {
        hint.textContent =
          "Print WiFi uses printer IP:port. Set in Configuration → Receipt Printer.";
      } else if (isIOS()) {
        hint.textContent =
          "iPhone: Print WiFi (IP/port). Bluetooth in Safari is blocked by Apple.";
      } else if (isAndroid()) {
        hint.textContent =
          "Android: Print WiFi (IP:port) or Print Bluetooth in Chrome.";
      } else {
        hint.textContent =
          "Print WiFi (IP:port) or Print Bluetooth (Chrome/Edge). Cutter: Configuration → Receipt Printer.";
      }
    }
    if (bt && isIOS()) {
      bt.textContent = "Print (iPhone)";
      bt.title = "iPhone: WiFi printer or AirPrint (Bluetooth not allowed in browser)";
    }
  }

  function bind() {
    var wifi = document.getElementById("qs-print-wifi");
    var bt = document.getElementById("qs-print-bluetooth");
    var delivery = document.getElementById("qs-print-delivery");
    if (!wifi && !bt && !delivery) {
      return;
    }
    var orderId =
      (wifi && wifi.dataset.orderId) ||
      (bt && bt.dataset.orderId) ||
      (delivery && delivery.dataset.orderId) ||
      (document.querySelector(".qs-print-actions") || {}).dataset.orderId;
    if (!orderId) {
      return;
    }
    updateHints();
    if (wifi) {
      wifi.addEventListener("click", function () {
        printWifi(orderId, wifi);
      });
    }
    if (bt) {
      bt.addEventListener("click", function () {
        printBluetooth(orderId, bt);
      });
    }
    if (delivery) {
      delivery.addEventListener("click", function () {
        printDelivery(orderId, delivery);
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
})();
