import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChoiceCard } from '.';

afterEach(cleanup);

describe('molecules/ChoiceCard', () => {
  it('is one button named by its title and detail', () => {
    const onClick = vi.fn();
    render(<ChoiceCard icon={null} title="SYNTH Workspace" detail="ws-1" onClick={onClick} />);
    fireEvent.click(screen.getByRole('button', { name: /SYNTH Workspace\s*ws-1/ }));
    expect(onClick).toHaveBeenCalledOnce();
  });
});
