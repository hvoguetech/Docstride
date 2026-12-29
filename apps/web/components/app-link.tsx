'use client';

/**
 * The app's Link: next/link, but a link to a project page uses its short address — "/alice/demo-project/board"
 * becomes "/demo-project/board" and "/alice/demo-project/issues/9" becomes "/demo-project/issue/DP-9" (see
 * publicPath in lib/issue-key). Use it instead of next/link everywhere in the app; code can keep building
 * /{owner}/{repo}/… paths, and the address people see and copy is always the short one.
 */
import NextLink from 'next/link';
import { forwardRef, type ComponentProps } from 'react';
import { publicPath, useIssueLinkUpdates } from '@/lib/issue-key';

type Props = ComponentProps<typeof NextLink>;

const AppLink = forwardRef<HTMLAnchorElement, Props>(function AppLink({ href, ...rest }, ref) {
  useIssueLinkUpdates();   // switch to the short/ID form once the project's details have loaded
  const to = typeof href === 'string' ? publicPath(href) : href;
  return <NextLink ref={ref} href={to} {...rest} />;
});

export default AppLink;
