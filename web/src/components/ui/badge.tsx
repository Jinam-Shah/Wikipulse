import { cva, type VariantProps } from "class-variance-authority";
import type { HTMLAttributes } from "react";

import { cn } from "@/lib/utils";

const badgeVariants = cva("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium", {
  variants: {
    variant: {
      default: "bg-slate-100 text-slate-700",
      live: "bg-emerald-100 text-emerald-800",
      warn: "bg-amber-100 text-amber-800",
      danger: "bg-red-100 text-red-800",
      info: "bg-sky-100 text-sky-800",
      ai: "bg-violet-100 text-violet-800",
    },
  },
  defaultVariants: { variant: "default" },
});

export function Badge({
  className, variant, ...props
}: HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
