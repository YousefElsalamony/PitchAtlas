import type { ReactNode } from "react";

export function MotionSection({
  children,
  className = "",
  id,
}: {
  children: ReactNode;
  className?: string;
  id?: string;
  delay?: number;
  y?: number;
  once?: boolean;
}) {
  return (
    <div id={id} className={className}>
      {children}
    </div>
  );
}

export default MotionSection;