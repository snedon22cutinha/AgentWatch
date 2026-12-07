import { ProjectGate } from "@/components/layout/ProjectGate";
import { ApiKeysSection } from "@/components/settings/ApiKeysSection";
import { PricingSection } from "@/components/settings/PricingSection";
import { ProjectsSection } from "@/components/settings/ProjectsSection";
import { PageHeader } from "@/components/ui/PageHeader";

export function SettingsPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Settings" />
      <ProjectsSection />
      <ProjectGate>
        {(project) => (
          <div className="space-y-4">
            <ApiKeysSection project={project} />
            <PricingSection project={project} />
          </div>
        )}
      </ProjectGate>
    </div>
  );
}
