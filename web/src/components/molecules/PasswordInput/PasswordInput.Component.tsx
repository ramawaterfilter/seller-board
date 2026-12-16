/* Layer: molecules > PasswordInput. Purpose: password input with a show / hide toggle
   (IconButton, 44 px, named for its action). */
import { useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { cx } from '../../../utils/cx';
import { IconButton } from '../../atoms/IconButton';
import { Input } from '../../atoms/Input';
import type { PasswordInputProps } from './PasswordInput.Types';

export function PasswordInput({ className, ...rest }: PasswordInputProps) {
  const [shown, setShown] = useState(false);
  return <div className={cx('flex items-center gap-1', className)}>
    <Input type={shown ? 'text' : 'password'} {...rest} />
    <IconButton label={shown ? 'Hide password' : 'Show password'} onClick={() => setShown(!shown)}
      icon={shown ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />} />
  </div>;
}
