"use client";

import { cn } from "@/lib/utils";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { LucideIcon } from "lucide-react";

export function Sidebar({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-border bg-card/80 text-foreground shadow-sm backdrop-blur md:flex",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function SidebarItem({
  href,
  icon: Icon,
  active,
  children,
  className,
}: {
  href: string;
  icon: LucideIcon;
  active: boolean;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <Button
      variant={active ? "secondary" : "ghost"}
      size="sm"
      asChild
      className={cn("w-full justify-start gap-2", className)}
    >
      <Link href={href}>
        <Icon className="size-4" />
        <span className="truncate">{children}</span>
      </Link>
    </Button>
  );
}
