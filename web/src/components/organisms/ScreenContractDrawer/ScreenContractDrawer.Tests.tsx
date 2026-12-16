import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { ScreenId } from '../../../routes';
import { SCREEN_CONTRACTS } from '../../../screenContracts.generated';
import { pathFor } from '../../../config/nav';
import { ScreenContractDrawer } from '.';

afterEach(cleanup);

interface Register {
  screens: { id: string; scope: string }[];
  features: { id: string; disposition: string; screens: string; calcs: string }[];
  requirements: { id: string; feature: string; priority: string }[];
}
const register = JSON.parse(
  readFileSync(join(process.cwd(), '..', 'engineering', 'scope_register.json'), 'utf8'),
) as Register;

describe('screen contracts are generated from the register', () => {
  it('match an independent recomputation of features and MUST requirements', () => {
    const inScope = register.screens.filter(s => s.scope === 'IN').map(s => s.id).sort();
    expect(Object.keys(SCREEN_CONTRACTS).sort()).toEqual(inScope);
    for (const id of inScope) {
      const features = register.features
        .filter(f => ['IN', 'CONDITIONAL'].includes(f.disposition) && f.screens.split(',').includes(id))
        .map(f => f.id).sort();
      const reqs = register.requirements
        .filter(r => r.priority === 'MUST' && features.includes(r.feature)).map(r => r.id).sort();
      const contract = SCREEN_CONTRACTS[id as ScreenId];
      expect(contract.features, id).toEqual(features);
      expect(contract.reqs, id).toEqual(reqs);
    }
  });
});

describe('organisms/ScreenContractDrawer', () => {
  it('opens the contract dialog from its button', () => {
    render(<ScreenContractDrawer screen="SCR-021" />);
    fireEvent.click(screen.getByRole('button', { name: /Screen contract/ }));
    expect(screen.getByText(SCREEN_CONTRACTS['SCR-021'].features.join(', '))).toBeDefined();
    expect(screen.getByText(pathFor('SCR-021'))).toBeDefined();
  });
});
