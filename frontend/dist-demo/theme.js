// Apply the saved theme before first paint (a blocking script in <head>; kept out of the
// HTML so the Content-Security-Policy needs no inline scripts).
try {
  const t = localStorage.getItem("tallied-theme");
  if (t === "light" || (!t && matchMedia("(prefers-color-scheme: light)").matches))
    document.documentElement.classList.remove("dark");
} catch {}
