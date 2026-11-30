// Galereya, lid formasi, mobil menyu, ipoteka kalkulyatori. Kutubxonalarsiz.
(() => {
  const burger = document.querySelector("[data-burger]");
  burger?.addEventListener("click", () => document.getElementById("nav")?.classList.toggle("is-open"));

  // Ipoteka: annuitet formulasi — oylik to'lov = K * r / (1 - (1 + r)^-n)
  document.querySelectorAll("form[data-calc]").forEach((f) => {
    const out = f.querySelector("output");
    const fmt = (n) => Math.round(n).toLocaleString("ru-RU").replace(/,/g, " ");
    const calc = () => {
      const price = +f.price.value, down = Math.min(95, Math.max(0, +f.down.value)) / 100;
      const n = Math.max(1, +f.years.value) * 12, r = Math.max(0, +String(f.rate.value).replace(",", ".")) / 1200;
      const loan = price * (1 - down);
      const pay = r ? loan * r / (1 - Math.pow(1 + r, -n)) : loan / n;
      out.textContent = isFinite(pay) ? `≈ ${fmt(pay)} $ / oy` : "—";
    };
    f.addEventListener("input", calc);
    calc();
  });

  if (window.innerWidth < 900) document.querySelectorAll("[data-filter]").forEach((d) => d.removeAttribute("open"));

  document.querySelectorAll("[data-gallery]").forEach((g) => {
    const track = g.querySelector(".gallery__track");
    const thumbs = [...g.querySelectorAll(".gallery__thumbs button")];
    const go = (i) => track.scrollTo({ left: i * track.clientWidth, behavior: "smooth" });
    const cur = () => Math.round(track.scrollLeft / track.clientWidth);
    g.querySelector(".gallery__nav--prev")?.addEventListener("click", () => go(Math.max(0, cur() - 1)));
    g.querySelector(".gallery__nav--next")?.addEventListener("click", () => go(Math.min(track.children.length - 1, cur() + 1)));
    thumbs.forEach((b) => b.addEventListener("click", () => go(+b.dataset.i)));
    const mark = () => thumbs.forEach((b, i) => b.toggleAttribute("aria-current", i === cur()));
    track.addEventListener("scroll", () => requestAnimationFrame(mark), { passive: true });
    mark();
  });

  document.querySelectorAll("form[data-lead]").forEach((form) => {
    const msg = form.querySelector(".lead__msg");
    const phone = form.querySelector("input[name=phone]");
    phone?.addEventListener("focus", () => { if (!phone.value) phone.value = "+998 "; });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = form.querySelector("button[type=submit]");
      btn.disabled = true;
      try {
        const res = await fetch(form.action, { method: "POST", body: new FormData(form), headers: { Accept: "application/json" } });
        const data = await res.json();
        msg.hidden = false;
        msg.textContent = data.message;
        msg.className = "lead__msg " + (data.ok ? "is-ok" : "is-err");
        if (data.ok) form.querySelectorAll("input:not([type=hidden]), textarea").forEach((i) => (i.value = ""));
      } catch {
        form.submit();
      } finally {
        btn.disabled = false;
      }
    });
  });
})();
