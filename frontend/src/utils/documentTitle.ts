/**
 * Pure helper for synchronizing `document.title` across CyberCantina views (WCAG 2.4.2).
 */

export interface DocumentTitleContext {
  authChecking?: boolean;
  serverUnreachable?: boolean;
  setupRequired?: boolean;
  hasUser?: boolean;
  campaignTitle?: string | null;
}

const APP_TITLE = "CyberCantina";

/** Format a concise, view-specific page title for the browser tab and screen readers. */
export function formatDocumentTitle(ctx: DocumentTitleContext): string {
  if (ctx.authChecking) return APP_TITLE;
  if (ctx.serverUnreachable) return `Server Unreachable — ${APP_TITLE}`;
  if (ctx.setupRequired) return `Setup — ${APP_TITLE}`;
  if (!ctx.hasUser) return `Sign In — ${APP_TITLE}`;
  const trimmedCampaign = ctx.campaignTitle?.trim();
  if (trimmedCampaign) return `${trimmedCampaign} — ${APP_TITLE}`;
  return `Home — ${APP_TITLE}`;
}
