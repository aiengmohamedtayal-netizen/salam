(function () {
  try {
    var saved = localStorage.getItem('amal_theme');
    var prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    var isDark = saved === 'dark' || (!saved && prefersDark);
    var root = document.documentElement;
    if (isDark) {
      root.classList.add('dark');
      root.setAttribute('data-theme', 'dark');
    } else {
      root.classList.remove('dark');
      root.setAttribute('data-theme', 'light');
    }
    var savedPalette = localStorage.getItem('amal_color_palette') || 'default';
    if (savedPalette === 'whatsapp') savedPalette = 'green';
    if (savedPalette === 'facebook') savedPalette = 'blue';
    if (savedPalette !== 'default' && savedPalette !== 'green' && savedPalette !== 'blue') {
      savedPalette = 'default';
    }
    root.setAttribute('data-color-palette', savedPalette);

    var themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) {
      var lightColor = savedPalette === 'green' ? '#059669' : savedPalette === 'blue' ? '#1d4ed8' : '#a169cf';
      themeMeta.setAttribute('content', isDark ? '#130d1b' : lightColor);
    }
  } catch {
    // Storage or matchMedia unavailable
  }
})();
