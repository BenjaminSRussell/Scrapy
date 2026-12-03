// UI feature flags (hints only, not authorization). Kept out of index.html so the
// page needs no inline <script> under serve.py's enforcing CSP (#245).
// jobs defaults on so the empty Jobs panel is in the IA (#996). Set jobs:false
// to hide that tab again (#1047). Flags are UI hints, not authorization.
window.__CC_FEATURES__ = window.__CC_FEATURES__ || {
    // Job API (#147). Start-crawl Submit stays disabled until this is true (#999).
    jobs: false,
    dark: true,
    // #1005: cache the shell (html/css/js) for an offline hard refresh.
    // Metrics are never cached. Set false to skip service-worker registration.
    sw: true,
    env: (window.__CC_ENV__ || 'local')
};
