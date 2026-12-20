// Browser error tracking (issue #8). Off unless NEXT_PUBLIC_SENTRY_DSN is set at build time.
// Nothing identifying a client goes to Sentry: no URLs' query strings, no form values,
// no breadcrumbs of page text; users are identified by id only.
import * as Sentry from "@sentry/react";

const DSN = process.env.NEXT_PUBLIC_SENTRY_DSN;
let started = false;

function scrub(event) {
  if (event.request) {
    delete event.request.cookies;
    delete event.request.data;
    if (event.request.url) event.request.url = event.request.url.split("?")[0];
    delete event.request.query_string;
  }
  if (event.user) event.user = event.user.id ? { id: event.user.id } : {};
  return event;
}

export function initMonitoring() {
  if (started || !DSN || typeof window === "undefined") return;
  Sentry.init({
    dsn: DSN,
    environment: process.env.NEXT_PUBLIC_VERCEL_ENV || process.env.NODE_ENV,
    release: process.env.NEXT_PUBLIC_VERCEL_GIT_COMMIT_SHA?.slice(0, 12),
    sendDefaultPii: false,
    tracesSampleRate: 0,
    beforeSend: scrub,
    // UI clicks and console text can contain client names: keep only navigation and API calls.
    beforeBreadcrumb: (crumb) => {
      if (crumb.category === "ui.click" || crumb.category === "ui.input" || crumb.category === "console") return null;
      if (crumb.data?.url) crumb.data.url = String(crumb.data.url).split("?")[0];
      return crumb;
    },
  });
  started = true;
}

export function identify(user, tenant) {
  if (!started) return;
  Sentry.setUser(user ? { id: user.id } : null);
  Sentry.setTag("tenant_id", tenant?.id || "none");
}

export function captureApiError(error, requestId) {
  if (!started || !error || error.status < 500) return;
  Sentry.captureException(error, { tags: { request_id: requestId || "unknown" } });
}

export const ErrorBoundary = Sentry.ErrorBoundary;
