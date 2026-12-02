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
    expect(disabledParentHtml).not.toContain('role="menu"');
  });

  it("wires primary and menu-item click callbacks cleanly", () => {
    const onPrimary = vi.fn();
    const onManual = vi.fn();
    const el = (
      <SplitActionButton
        primaryLabel="Guided Setup"
        onPrimaryClick={onPrimary}
        defaultOpen={true}
        menuItems={[
          {
            id: "manual-setup",
            label: "Manual Setup",
            onClick: onManual,
          },
        ]}
      />
    );

    expect(el.props.onPrimaryClick).toBe(onPrimary);
    expect(el.props.menuItems[0].onClick).toBe(onManual);
    el.props.onPrimaryClick();
    el.props.menuItems[0].onClick();
    expect(onPrimary).toHaveBeenCalledTimes(1);
    expect(onManual).toHaveBeenCalledTimes(1);
  });
});
