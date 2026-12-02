import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { Sparkles, SlidersHorizontal } from "lucide-react";
import { SplitActionButton } from "../shared/SplitActionButton";

describe("SplitActionButton", () => {
  it("degrades to a single button without toggle chevron when menuItems is empty", () => {
    const html = renderToStaticMarkup(
      <SplitActionButton
        primaryLabel="Guided Setup"
        primaryIcon={<Sparkles size={13} />}
        onPrimaryClick={vi.fn()}
        menuItems={[]}
        variantClass="btn-purple"
        buttonClassName="btn-sm"
        testId="setup-btn"
      />
    );

    expect(html).toContain("Guided Setup");
    expect(html).toContain("btn-purple");
    expect(html).toContain("btn-sm");
    expect(html).not.toContain("ui-split-btn__toggle");
    expect(html).not.toContain('role="menu"');
  });

  it("renders split toggle with menu ARIA attributes and closed menu by default", () => {
    const html = renderToStaticMarkup(
      <SplitActionButton
        primaryLabel="Guided Setup"
        primaryIcon={<Sparkles size={13} />}
        onPrimaryClick={vi.fn()}
        toggleAriaLabel="More setup options"
        buttonClassName="btn-sm"
        testId="setup-split"
        menuItems={[
          {
            id: "manual-setup",
            label: "Manual Setup",
            icon: <SlidersHorizontal size={13} />,
            onClick: vi.fn(),
            testId: "manual-setup-item",
          },
        ]}
      />
    );

    expect(html).toContain("ui-split-btn__main");
    expect(html).toContain("ui-split-btn__toggle");
    expect(html).toContain('aria-haspopup="menu"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain('aria-label="More setup options"');
    expect(html).not.toContain('role="menu"');
  });

  it("renders open menu items when defaultOpen is true and hides menu when disabled", () => {
    const openHtml = renderToStaticMarkup(
      <SplitActionButton
        primaryLabel="Guided Setup"
        onPrimaryClick={vi.fn()}
        menuAlign="left"
        menuDirection="down"
        defaultOpen={true}
        menuItems={[
          {
            id: "manual-setup",
            label: "Manual Setup",
            icon: <SlidersHorizontal size={13} />,
            onClick: vi.fn(),
            testId: "manual-setup-item",
          },
          {
            id: "disabled-item",
            label: "Disabled Action",
            onClick: vi.fn(),
            disabled: true,
          },
        ]}
      />
    );

    expect(openHtml).toContain('aria-expanded="true"');
    expect(openHtml).toContain('role="menu"');
    expect(openHtml).toContain("ui-split-btn__menu--down");
    expect(openHtml).toContain("ui-split-btn__menu--left");
    expect(openHtml).toContain('role="menuitem"');
    expect(openHtml).toContain("Manual Setup");
    expect(openHtml).toContain("Disabled Action");
    expect(openHtml).toMatch(/disabled=""[^>]*>.*Disabled Action/);

    const disabledParentHtml = renderToStaticMarkup(
      <SplitActionButton
        primaryLabel="Guided Setup"
        onPrimaryClick={vi.fn()}
        disabled={true}
        defaultOpen={true}
        menuItems={[
          {
            id: "manual-setup",
            label: "Manual Setup",
            onClick: vi.fn(),
          },
        ]}
      />
    );
    expect(disabledParentHtml).toContain('aria-expanded="false"');
    expect(disabledParentHtml).not.toContain("aria-controls");
    expect(disabledParentHtml).not.toContain('role="menu"');
  });

  it("applies menuDirection/menuAlign classes and data-testid attributes across split controls", () => {
    const html = renderToStaticMarkup(
      <SplitActionButton
        primaryLabel="Guided Setup"
        onPrimaryClick={vi.fn()}
        menuAlign="right"
        menuDirection="up"
        defaultOpen={true}
        testId="setup-split"
        menuItems={[
          {
            id: "manual-setup",
            label: "Manual Setup",
            icon: <SlidersHorizontal size={13} />,
            onClick: vi.fn(),
            testId: "manual-setup-item",
          },
        ]}
      />
    );

    expect(html).toContain('data-testid="setup-split"');
    expect(html).toContain('data-testid="setup-split-toggle"');
    expect(html).toContain('data-testid="manual-setup-item"');
    expect(html).toContain("ui-split-btn__menu--up");
    expect(html).toContain("ui-split-btn__menu--right");
  });
});
