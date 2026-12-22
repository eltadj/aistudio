import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

/** shadcn/ui button, on the studio tokens. Violet (`claude`) is only for Claude's actions. */
export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-chip text-sm font-medium whitespace-nowrap transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-ink text-canvas hover:bg-white",
        outline: "border border-line-strong bg-raised text-ink hover:bg-overlay",
        ghost: "text-ink-muted hover:bg-overlay hover:text-ink",
        claude: "bg-claude-soft text-claude-ink ring-1 ring-claude/60 hover:bg-claude/30",
        danger: "bg-danger-soft text-danger ring-1 ring-danger/50 hover:bg-danger/20",
      },
      size: {
        default: "h-9 px-3 [&_svg]:size-4",
        lg: "h-11 px-5 text-base [&_svg]:size-5",
        sm: "h-7 px-2 text-xs [&_svg]:size-3.5",
        icon: "size-8 [&_svg]:size-4",
        "icon-xs": "size-5 rounded [&_svg]:size-3",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

export function Button({
  className,
  variant,
  size,
  asChild = false,
  type = "button",
  ...props
}: ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return (
    <Comp
      data-slot="button"
      data-variant={variant ?? "default"}
      type={asChild ? undefined : type}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  );
}
