export interface ErrorStateProps {
  /** Safe, human-readable message (never a stack trace or provider body). */
  message: string;
  retry?: () => void;
}
