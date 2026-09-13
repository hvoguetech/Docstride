'use client';

// Shared product context for the product's tab routes (Overview · Specs · Knowledge · Activity ·
// Settings). The product layout fetches the product + its specs once and provides them here, so each
// tab route reads the same data without refetching. Replaces the old single-page `useState` tab model
// now that the tabs are real left-rail routes.

import { createContext, useContext } from 'react';
import type { Product, SpecRow, Metrics } from '../product-shared';

export interface ProductCtx {
  slug: string;
  productId: string;
  product: Product;
  specs: SpecRow[];
  metrics: Metrics;
  docTypes: { slug: string; name: string }[];
  busy: boolean;                  // specs listing still loading
  creating: boolean;              // a new spec is being created
  refetch: () => void;
  newSpec: () => void;                // create a spec on this product, then open it in the editor
  openSpec: (docId: string) => void;  // open an existing spec in the document editor
}

const Ctx = createContext<ProductCtx | null>(null);
export const ProductProvider = Ctx.Provider;

export function useProductCtx(): ProductCtx {
  const v = useContext(Ctx);
  if (!v) throw new Error('useProductCtx must be used inside the product layout');
  return v;
}
