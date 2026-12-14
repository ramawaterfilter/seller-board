import { AlertCircle, ArrowRight } from 'lucide-react';

export function ErrorState({ message, retry }: { message: string; retry?: () => void }) {
  return <div className="error-notice" role="alert"><AlertCircle size={19} />
    <span>{message}</span>{retry && <button className="text-button" onClick={retry}>
      Try again <ArrowRight size={15} /></button>}</div>;
}

/* Legacy name kept so existing pages keep working. */
export const ErrorNotice = ErrorState;
