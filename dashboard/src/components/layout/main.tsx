"use client";

import { Sidebar, SidebarItem } from "@/components/layout/sidebar";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { Button } from "@/components/ui/button";
import { Bot, FileText, GitBranch, LayoutDashboard, Settings, Shield } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import { cn } from "@/lib/utils";

export function MainLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();

  const navItems = [
    { id: "runs", label: "Runs", href: "/", icon: LayoutDashboard },
    { id: "artifacts", label: "Artifacts", href: "/artifacts", icon: FileText },
    { id: "agents", label: "Agents", href: "/agents", icon: Bot },
    { id: "evals", label: "Traces & Evals", href: "/evals", icon: Shield },
    { id: "settings", label: "Settings", href: "/settings", icon: Settings },
  ];

  return (
    <div className="min-h-screen md:flex">
      <Sidebar>
        <div className="flex items-center justify-between border-b border-border px-3 py-3">
          <div>
            <span className="block font-mono text-sm font-bold">AI Startup</span>
            <span className="text-xs text-muted-foreground">Multi-agent software studio</span>
          </div>
          <ThemeToggle />
        </div>
        <nav className="flex-1 space-y-1 p-2">
          {navItems.map((item) => (
            <SidebarItem
              key={item.id}
              href={item.href}
              active={pathname === item.href}
              icon={item.icon}
              className={cn(pathname === item.href && "bg-accent")}
            >
              {item.label}
            </SidebarItem>
          ))}
        </nav>
        <div className="border-t border-border p-2">
          <Button variant="ghost" size="sm" className="w-full justify-start" asChild>
            <Link
              href="https://github.com/YoungHu2023/AI-Startup"
              target="_blank"
              rel="noreferrer"
            >
              <GitBranch className="size-4" />
              GitHub
            </Link>
          </Button>
        </div>
      </Sidebar>

      <div className="sticky top-0 z-20 border-b border-border bg-card/90 px-3 py-2 backdrop-blur md:hidden">
        <div className="mb-2 flex items-center justify-between">
          <div>
            <span className="block font-mono text-sm font-bold">AI Startup</span>
            <span className="text-xs text-muted-foreground">Multi-agent software studio</span>
          </div>
          <ThemeToggle />
        </div>
        <nav className="flex gap-1 overflow-x-auto">
          {navItems.map((item) => (
            <Button
              key={item.id}
              variant={pathname === item.href ? "secondary" : "ghost"}
              size="sm"
              asChild
              className="shrink-0"
            >
              <Link href={item.href}>
                <item.icon className="size-4" />
                {item.label}
              </Link>
            </Button>
          ))}
        </nav>
      </div>

      <motion.main
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -10 }}
        className="min-w-0 flex-1 p-4 md:p-6"
      >
        {children}
      </motion.main>
    </div>
  );
}
