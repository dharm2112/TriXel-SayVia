export interface SkeletonProps {
  className?: string;
}

export function Skeleton({ className = "h-4 w-full" }: SkeletonProps) {
  return (
    <div
      aria-hidden="true"
      className={`rounded-[8px] bg-slate-200/80 animate-pulse ${className}`}
    />
  );
}
