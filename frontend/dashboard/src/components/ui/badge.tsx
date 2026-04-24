import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/cn";

const badgeVariants = cva(
  "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium",
  {
    variants: {
      variant: {
        neutral:
          "border-[--color-plantiva-border] bg-[--color-plantiva-surface-muted] text-[--color-plantiva-ink-muted]",
        success:
          "border-transparent bg-[--color-plantiva-accent-soft] text-[--color-plantiva-primary]",
        warning:
          "border-transparent bg-[--color-plantiva-warning-bg] text-[--color-plantiva-warning]",
        danger:
          "border-transparent bg-[--color-plantiva-danger-bg] text-[--color-plantiva-danger]",
      },
    },
    defaultVariants: { variant: "neutral" },
  },
);

export type BadgeProps = React.HTMLAttributes<HTMLSpanElement> &
  VariantProps<typeof badgeVariants>;

export function Badge({ className, variant, ...rest }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...rest} />;
}
