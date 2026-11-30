// Xaritalar: e'lon sahifasidagi kichik xarita va /xarita sahifasidagi katta xarita (Leaflet, OpenStreetMap).
(() => {
  if (!window.L) return;
  const tiles = () => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  });
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const pin = (text, rent) => L.divIcon({ className: "pin-wrap", html: `<span class="pin ${rent ? "pin--rent" : ""}">${esc(text)}</span>`, iconSize: null });

  // E'lon sahifasi: bitta nuqta
  const small = document.getElementById("map");
  if (small) {
    const ll = [+small.dataset.lat, +small.dataset.lng];
    const m = L.map(small, { scrollWheelZoom: false }).setView(ll, 15);
    tiles().addTo(m);
    L.circle(ll, { radius: 120, color: "#b98e33", weight: 2, fillColor: "#cfa955", fillOpacity: .25 }).addTo(m);
  }

  // Katta xarita: barcha e'lonlar narx belgilari bilan
  const big = document.getElementById("bigmap");
  if (big) {
    const m = L.map(big).setView([41.3111, 69.2797], 11);
    tiles().addTo(m);
    fetch(big.dataset.src).then((r) => r.json()).then((items) => {
      const pts = [];
      items.forEach((p) => {
        const mk = L.marker([p.lat, p.lng], { icon: pin(p.price_short, p.deal === "rent") }).addTo(m);
        mk.bindPopup(`<a class="mpop" href="/uy/${p.id}">${p.img ? `<img src="${esc(p.img)}" alt="">` : "<span></span>"}
          <span><b>${esc(p.price)}</b>${esc(p.title)}<br><span class="muted">${esc(p.landmark || "")}</span></span></a>`);
        pts.push([p.lat, p.lng]);
      });
      if (pts.length) m.fitBounds(pts, { padding: [40, 40], maxZoom: 14 });
    });
  }
})();
