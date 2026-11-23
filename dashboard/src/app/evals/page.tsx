"use client";

import { MainLayout } from "@/components/layout/main";
import { Card } from "@/components/ui/card";
import { Shield } from "lucide-react";

export default function EvalsPage() {
  return (
    <MainLayout>
      <div className="flex flex-col h-full">
        <h1 className="text-2xl font-bold mb-4 flex items-center gap-2">
          <Shield className="size-6" /> Traces & Evals
        </h1>
        <Card className="p-6 flex-1 flex items-center justify-center text-center">
          <div>
            <p className="text-muted-foreground mb-4">
              Open a run to review its trace events and evaluation reports.
            </p>
          </div>
        </Card>
      </div>
    </MainLayout>
  );
}
