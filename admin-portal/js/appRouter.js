/**
 * Admin shell router. Extends the shared `_appRouter` (declared in
 * appRouter-core.js, which holds the single source of truth for backend
 * credentials) with the admin-specific routing: route config loading,
 * module HTML/CSS/JS injection, breadcrumbs, and side-nav sync.
 *
 * Loaded AFTER appRouter-core.js.
 *
 * No auth gate yet: there is no database, so there is nothing to sign in
 * against. When auth lands, gate init() and loadContent() on a session the
 * way the FruitLive admin shell does.
 */
(function () {
    _appRouter.routeConfigPath = './js/appRouteConfig.json';

    Object.assign(_appRouter, {

        init: async () => {
            const routeParams = sessionStorage.getItem('routeParams');
            if (routeParams) {
                try { _appRouter.routeParams = JSON.parse(routeParams); }
                catch (e) { /* ignore */ }
            }

            const breadCrumbs = sessionStorage.getItem('breadCrumbs');
            if (breadCrumbs) {
                try { _appRouter.breadCrumbs = JSON.parse(breadCrumbs); }
                catch (e) { /* ignore */ }
            }

            await _appRouter.loadRouteConfig();

            // Last visited page wins; `?route=<name>` deep links override.
            let activePage = localStorage.getItem('lastActivePage')
                || sessionStorage.getItem('lastActivePage')
                || '';
            try {
                const routeParam = new URLSearchParams(window.location.search).get('route');
                if (routeParam) activePage = routeParam;
            } catch (e) { /* ignore */ }

            if (!activePage || !_appRouter.routeConfig[activePage]) {
                activePage = _appRouter.defaultRoute;
            }

            sessionStorage.setItem('lastActivePage', activePage);
            _appRouter.currentRoute = activePage;

            $('a[route]').removeClass('active');
            $('a[route="' + activePage + '"]').addClass('active');

            const loadContent_result = await _appRouter.loadContent({
                routeName: activePage,
                elementSelector: _appRouter.contentContainer
            });
            if (!loadContent_result.success) {
                console.error('failed to load content', loadContent_result.errors);
            }

            // Bind navigation events for all nav links with route attribute
            $(document).on('click', 'a[route]', async (e) => {
                e.preventDefault();
                const routeName = $(e.currentTarget).attr('route');
                if (!routeName) return;

                $('a[route]').removeClass('active');
                $('a[route="' + routeName + '"]').addClass('active');

                _appRouter.routeTo(routeName);
                $(window).scrollTop(0);
            });
        },

        loadRouteConfig: () => {
            return fetch(_appRouter.routeConfigPath)
                .then(response => {
                    if (!response.ok) {
                        throw new Error('error fetching config: ' + response.status);
                    }
                    return response.json();
                })
                .then(data => {
                    _appRouter.basePath = data.basePath;
                    _appRouter.defaultRoute = data.defaultRoute;
                    _appRouter.contentContainer = data.contentContainer;
                    _appRouter.routeConfig = data.appRoutes;

                    // Credentials are set synchronously in appRouter-core.js.
                    // Only non-DB env settings come from the JSON.
                    const environmentSetting = (data.environmentSettings && (
                        data.environmentSettings[_appRouter.environment]
                        || data.environmentSettings.default
                    )) || {};
                    _appRouter.env = environmentSetting;
                })
                .catch(error => {
                    console.error('There was a problem fetching the config:', error);
                });
        },

        loadContent: async ({ routeName, elementSelector }) => {
            const loadId = ++_appRouter.loadGeneration;

            console.info('appRouter.loadContent', routeName);

            let result = { success: false, errors: [] };

            const route = _appRouter.routeConfig[routeName];
            if (!route) {
                result.errors.push('no route config found for ' + routeName);
                return result;
            }

            const { path, html, js, css } = route;
            const resourcePath = `${_appRouter.basePath}/${path}`;

            const loadCSS_result = await _appRouter.loadCSS(css, resourcePath);
            if (loadCSS_result.errors.length) {
                result.errors = result.errors.concat(loadCSS_result.errors);
            }

            const fetchHtml_result = await _appRouter.fetchHtml(`${resourcePath}/${html}`);

            if (loadId !== _appRouter.loadGeneration) {
                result.errors.push(`stale load discarded: ${routeName}`);
                return result;
            }

            if (!fetchHtml_result.success) {
                result.errors.push(`no html found ${routeName}: ${resourcePath}/${html}`);
                return result;
            }

            let content = fetchHtml_result.data;
            content = content.replace(/{basePath}/g, resourcePath);

            if (loadId !== _appRouter.loadGeneration) {
                result.errors.push(`stale load discarded before inject: ${routeName}`);
                return result;
            }

            $(elementSelector).html(content);
            _appRouter.currentRoute = routeName;
            _appRouter.loadBreadCrumbs('#breadcrumb-container');

            try {
                document.dispatchEvent(new CustomEvent('argus:route-loaded', {
                    detail: { routeName: routeName, container: document.querySelector(elementSelector) }
                }));
            } catch (e) { /* ignore */ }

            const loadJSCode_result = await _appRouter.loadJSCode(js, resourcePath);
            if (loadJSCode_result.errors.length) {
                console.error('failed to load the following js files', loadJSCode_result.errors);
                result.errors = result.errors.concat(loadJSCode_result.errors);
            }

            if (result.errors.length === 0) {
                result.success = true;
            }

            if (loadId !== _appRouter.loadGeneration) {
                return result;
            }

            // Initialize module after loading with a small delay to ensure scripts executed
            if (_appRouter.moduleInitTimer) {
                clearTimeout(_appRouter.moduleInitTimer);
            }
            _appRouter.moduleInitTimer = setTimeout(() => {
                if (loadId !== _appRouter.loadGeneration) return;
                _appRouter.moduleInitTimer = null;
                _appRouter.initializeModule(routeName);
            }, 100);

            return result;
        },

        initializeModule: (routeName) => {
            // Map route names to module initialization functions. Each module's
            // js defines a global initialize<Module>() — add new modules here.
            const moduleInitializers = {
                'dashboard': () => {
                    if (typeof initializeDashboard === 'function') initializeDashboard();
                },
                'signals': () => {
                    if (typeof initializeSignals === 'function') initializeSignals();
                },
                'trades': () => {
                    if (typeof initializeTrades === 'function') initializeTrades();
                },
                'brain': () => {
                    if (typeof initializeBrain === 'function') initializeBrain();
                },
                'settings': () => {
                    if (typeof initializeSettings === 'function') initializeSettings();
                }
            };

            const initializer = moduleInitializers[routeName];
            if (initializer) {
                try {
                    initializer();
                } catch (error) {
                    console.error(`Error initializing module ${routeName}:`, error);
                }
            } else {
                console.warn(`No initializer found for module: ${routeName}`);
            }
        },

        routeTo: (routeName, addBreadCrumb, params) => {
            sessionStorage.setItem('lastActivePage', routeName);
            localStorage.setItem('lastActivePage', routeName);
            _appRouter.currentRoute = routeName;

            // Sync the side-nav active state for programmatic navigation
            // (e.g. dashboard tiles). The click handler only fires on real clicks.
            if (routeName) {
                $('a[route]').removeClass('active');
                $('a[route="' + routeName + '"]').addClass('active');
            }

            if (addBreadCrumb === true && routeName) {
                _appRouter.addBreadCrumb({ routeName, params });
            }

            _appRouter.loadContent({
                routeName: routeName,
                elementSelector: _appRouter.contentContainer
            }).then(() => {
                $(window).scrollTop(0);
            });
        },

        addBreadCrumb: ({ routeName, params }) => {
            if (!routeName) {
                console.warn('cannot add breadcrumb for blank routeName');
                return;
            }

            _appRouter.routeParams[routeName] = params;

            const existingIndex = _appRouter.breadCrumbs.indexOf(routeName);
            if (existingIndex > -1) {
                _appRouter.breadCrumbs.splice(existingIndex + 1);
            } else {
                _appRouter.breadCrumbs.push(routeName);
            }

            sessionStorage.setItem('breadCrumbs', JSON.stringify(_appRouter.breadCrumbs));
            sessionStorage.setItem('routeParams', JSON.stringify(_appRouter.routeParams));

            return _appRouter.breadCrumbs;
        },

        loadPrevBreadCrumb: () => {
            if (_appRouter.breadCrumbs.length > 1) {
                _appRouter.breadCrumbs.pop();
                const previousRoute = _appRouter.breadCrumbs[_appRouter.breadCrumbs.length - 1];

                sessionStorage.setItem('breadCrumbs', JSON.stringify(_appRouter.breadCrumbs));
                sessionStorage.setItem('routeParams', JSON.stringify(_appRouter.routeParams));

                _appRouter.loadContent({
                    routeName: previousRoute,
                    elementSelector: _appRouter.contentContainer
                }).then(() => {
                    $(window).scrollTop(0);
                });
            } else {
                console.warn('No previous breadcrumb to go back to.');
            }
        },

        loadBreadCrumbs: (containerElement) => {
            const routeName = _appRouter.currentRoute;
            const routeConfig = (routeName && _appRouter.routeConfig[routeName]) || {};
            const label = routeConfig.description || routeName || '';

            const breadCrumbNav =
                `<nav aria-label="breadcrumb"><ol class="breadcrumb mb-0">` +
                `<li class="breadcrumb-item"><a data-route-name="${_appRouter.defaultRoute}" href="#">Argus</a></li>` +
                `<li class="breadcrumb-item active" aria-current="page">${label}</li>` +
                `</ol></nav>`;

            $(containerElement).html(breadCrumbNav);

            $(containerElement).find('.breadcrumb-item a').on('click', (evt) => {
                evt.preventDefault();
                const target = $(evt.currentTarget).data().routeName;
                _appRouter.routeTo(target);
            });

            return breadCrumbNav;
        },

        clearBreadCrumbs: (excludeFirstBreadCrumb) => {
            if (excludeFirstBreadCrumb) {
                _appRouter.breadCrumbs = _appRouter.breadCrumbs.slice(0, 1);
            } else {
                _appRouter.breadCrumbs = [];
            }
            sessionStorage.setItem('breadCrumbs', JSON.stringify(_appRouter.breadCrumbs));
        },

        loadJSCode: async (jsFiles, resourcePath) => {
            const result = { success: true, errors: [] };

            if (!jsFiles || !Array.isArray(jsFiles) || jsFiles.length === 0) {
                return result;
            }

            for (const jsFile of jsFiles) {
                try {
                    const resolvedJs =
                        typeof jsFile === 'string' && (jsFile.startsWith('http://') || jsFile.startsWith('https://'))
                            ? jsFile
                            : `${resourcePath}/${jsFile}`;

                    // Dedup by the *resolved, canonical* URL rather than the raw
                    // literal path — different routes can reference the same
                    // physical script via different relative paths, and loading
                    // it twice creates two instances of module-level state.
                    const canonicalJsUrl = new URL(resolvedJs, document.baseURI).href;
                    const scriptId = `script-${canonicalJsUrl.replace(/[^a-zA-Z0-9]/g, '-')}`;
                    if (document.getElementById(scriptId)) {
                        continue; // Script already loaded
                    }

                    const script = document.createElement('script');
                    script.id = scriptId;
                    script.src = _appRouter.addVersionToUrl(resolvedJs);
                    script.async = true;
                    script.defer = false;

                    await new Promise((resolve, reject) => {
                        const timeout = setTimeout(() => {
                            reject(new Error(`Timeout loading script: ${jsFile}`));
                        }, 30000);

                        script.onload = () => {
                            clearTimeout(timeout);
                            // Small delay to ensure the script is fully executed
                            setTimeout(resolve, 50);
                        };
                        script.onerror = () => {
                            clearTimeout(timeout);
                            reject(new Error(`Failed to load script: ${jsFile}`));
                        };
                        document.head.appendChild(script);
                    });
                } catch (error) {
                    const errorMsg = `Error loading JavaScript file ${jsFile}: ${error.message}`;
                    console.error(errorMsg, error);
                    result.errors.push(errorMsg);
                }
            }

            if (result.errors.length > 0) {
                result.success = false;
            }
            return result;
        },

        loadCSS: async (cssFiles, resourcePath) => {
            const result = { success: true, errors: [] };

            if (!cssFiles || !Array.isArray(cssFiles) || cssFiles.length === 0) {
                return result;
            }

            for (const cssFile of cssFiles) {
                try {
                    const linkId = `link-${cssFile.replace(/[^a-zA-Z0-9]/g, '-')}`;
                    if (document.getElementById(linkId)) {
                        continue; // Stylesheet already loaded
                    }

                    const link = document.createElement('link');
                    link.id = linkId;
                    link.rel = 'stylesheet';
                    link.type = 'text/css';
                    const resolvedCss =
                        typeof cssFile === 'string' && (cssFile.startsWith('http://') || cssFile.startsWith('https://'))
                            ? cssFile
                            : `${resourcePath}/${cssFile}`;
                    link.href = _appRouter.addVersionToUrl(resolvedCss);

                    await new Promise((resolve, reject) => {
                        link.onload = resolve;
                        link.onerror = () => reject(new Error(`Failed to load stylesheet: ${cssFile}`));
                        document.head.appendChild(link);
                    });
                } catch (error) {
                    console.error(`Error loading CSS file ${cssFile}:`, error);
                    result.errors.push(`Error loading ${cssFile}: ${error.message}`);
                }
            }

            if (result.errors.length > 0) {
                result.success = false;
            }
            return result;
        },

        fetchHtml: async (htmlPath) => {
            const result = { success: false, data: null, errors: [] };
            try {
                const response = await fetch(_appRouter.addVersionToUrl(htmlPath));
                if (!response.ok) {
                    throw new Error(`HTTP error! status: ${response.status}`);
                }
                result.success = true;
                result.data = await response.text();
            } catch (error) {
                console.error(`Error fetching HTML from ${htmlPath}:`, error);
                result.errors.push(`Error fetching HTML: ${error.message}`);
            }
            return result;
        }
    });
})();
