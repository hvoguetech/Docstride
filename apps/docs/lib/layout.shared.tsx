import type { BaseLayoutProps } from 'fumadocs-ui/layouts/shared';

/**
 * Shared chrome (nav title, links) for every layout.
 */
export function baseOptions(): BaseLayoutProps {
  return {
    nav: {
      // Clicking the title returns to the docs home. Next's basePath ('/docs')
      // prepends the prefix, so '/' resolves to '/docs'.
      title: 'Atlas Docs',
      url: '/',
    },
  };
}
