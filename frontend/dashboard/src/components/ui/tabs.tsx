import * as React from "react";
import { Tabs as RadixTabs } from "radix-ui";
import { cn } from "@/lib/cn";

export const Tabs = RadixTabs.Root;

export const TabsList = React.forwardRef<
  React.ComponentRef<typeof RadixTabs.List>,
  React.ComponentPropsWithoutRef<typeof RadixTabs.List>
>(({ className, ...rest }, ref) => (
  <RadixTabs.List
    ref={ref}
    className={cn(
      "inline-flex items-center gap-1 rounded-md border border-[--color-plantiva-border] bg-white p-1 shadow-sm",
      className,
    )}
    {...rest}
  />
));
TabsList.displayName = "TabsList";

export const TabsTrigger = React.forwardRef<
  React.ComponentRef<typeof RadixTabs.Trigger>,
  React.ComponentPropsWithoutRef<typeof RadixTabs.Trigger>
>(({ className, ...rest }, ref) => (
  <RadixTabs.Trigger
    ref={ref}
    className={cn(
      "inline-flex items-center gap-2 rounded px-3 py-1.5 text-sm font-medium text-[--color-plantiva-ink-muted] transition-colors hover:text-[--color-plantiva-ink] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[--color-plantiva-primary] disabled:pointer-events-none disabled:opacity-50 data-[state=active]:bg-[--color-plantiva-accent-soft] data-[state=active]:text-[--color-plantiva-primary]",
      className,
    )}
    {...rest}
  />
));
TabsTrigger.displayName = "TabsTrigger";

export const TabsContent = React.forwardRef<
  React.ComponentRef<typeof RadixTabs.Content>,
  React.ComponentPropsWithoutRef<typeof RadixTabs.Content>
>(({ className, ...rest }, ref) => (
  <RadixTabs.Content
    ref={ref}
    className={cn(
      "mt-6 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[--color-plantiva-primary]",
      className,
    )}
    {...rest}
  />
));
TabsContent.displayName = "TabsContent";
