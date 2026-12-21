'use client';

import type { MockupContent, ViewerProps } from '@/lib/editors/types';
import { MockupFrame } from './mockup-frame';

export default function MockupViewer({ value, compact }: ViewerProps<MockupContent>) {
  if (compact) {
    return <div className="pointer-events-none h-full w-full"><MockupFrame html={value.html} fit height={800} /></div>;
  }
  return <MockupFrame html={value.html} height={600} annotatable />;
}
