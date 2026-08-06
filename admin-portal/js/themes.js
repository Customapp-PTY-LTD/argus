/**
 * Argus Theme System — follows the FruitLive ThemeManager convention.
 * Four themes; each is a token block in css/main.css selected by
 * [data-theme] on <html>. The topbar button opens a picker menu.
 *
 * The <head> pre-paint script applies the saved theme before first render;
 * this manager owns switching afterwards and announces changes via the
 * 'argus:theme-changed' event (the dashboard re-draws its chart on it).
 */

const ThemeManager = {
    STORAGE_KEY: 'argus_theme',

    themes: {
        'aegean': { name: 'Aegean', icon: 'fa-water', description: 'White marble, gold & Aegean blue', isDark: false },
        'nyx': { name: 'Nyx', icon: 'fa-moon', description: 'Night over the Aegean', isDark: true },
        'amphora': { name: 'Amphora', icon: 'fa-jar', description: 'Cream & terracotta pottery', isDark: false },
        'olive': { name: 'Olive Grove', icon: 'fa-leaf', description: 'Soft olive & gold', isDark: false }
    },

    current: 'aegean',

    init: function () {
        let saved = null;
        try { saved = localStorage.getItem(this.STORAGE_KEY); } catch (e) { /* ignore */ }
        if (saved === 'watchdesk' || saved === 'dark') saved = 'nyx';  // retired theme
        this.apply(saved && this.themes[saved] ? saved : 'aegean');

        this._buildMenu();
    },

    apply: function (key) {
        const theme = this.themes[key];
        if (!theme) return;
        this.current = key;

        if (key === 'aegean') {
            document.documentElement.removeAttribute('data-theme');
        } else {
            document.documentElement.setAttribute('data-theme', key);
        }

        try { localStorage.setItem(this.STORAGE_KEY, key); } catch (e) { /* ignore */ }

        const btn = document.getElementById('agThemeToggle');
        if (btn) {
            btn.innerHTML = '<i class="fas ' + theme.icon + '"></i>';
            btn.title = 'Theme: ' + theme.name;
        }
        this._markActive();

        try {
            document.dispatchEvent(new CustomEvent('argus:theme-changed', { detail: { theme: key } }));
        } catch (e) { /* ignore */ }
    },

    _markActive: function () {
        document.querySelectorAll('.ag-theme-item').forEach(item =>
            item.classList.toggle('active', item.dataset.theme === this.current));
    },

    _buildMenu: function () {
        const btn = document.getElementById('agThemeToggle');
        const menu = document.getElementById('agThemeMenu');
        if (!btn || !menu) return;

        menu.innerHTML = Object.entries(this.themes).map(([key, t]) =>
            `<button type="button" class="ag-theme-item" data-theme="${key}" role="option">
                <i class="fas ${t.icon}"></i>
                <span class="t-name">${t.name}</span>
                <span class="t-desc">${t.description}</span>
            </button>`).join('');
        this._markActive();

        const closeMenu = () => {
            menu.hidden = true;
            btn.setAttribute('aria-expanded', 'false');
        };
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            menu.hidden = !menu.hidden;
            btn.setAttribute('aria-expanded', String(!menu.hidden));
        });
        menu.addEventListener('click', (e) => {
            const item = e.target.closest('[data-theme]');
            if (!item) return;
            this.apply(item.dataset.theme);
            closeMenu();
        });
        document.addEventListener('click', (e) => {
            if (!menu.hidden && !menu.contains(e.target) && e.target !== btn) closeMenu();
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') closeMenu();
        });
    }
};
