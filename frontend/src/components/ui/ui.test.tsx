import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AudioWaveform } from "@/components/voice/audio-waveform";
import {
  Alert,
  Badge,
  BarChart,
  Button,
  Card,
  EmptyState,
  FieldLabel,
  Input,
  Skeleton,
} from "./index";

describe("Phase A: VoiceCare UI primitives", () => {
  it("renders Button, Card, Badge, and Alert with accessible attributes", () => {
    const html = renderToStaticMarkup(
      <Card variant="elevated">
        <Badge tone="teal" mono>
          A-101
        </Badge>
        <Alert tone="danger" title="Connection error">
          Could not reach server.
        </Alert>
        <FieldLabel htmlFor="test-input">Patient Name</FieldLabel>
        <Input id="test-input" placeholder="Enter name" />
        <Button size="kiosk">Book Appointment</Button>
      </Card>,
    );

    expect(html).toContain("A-101");
    expect(html).toContain('role="alert"');
    expect(html).toContain('for="test-input"');
    expect(html).toContain("Book Appointment");
  });

  it("renders BarChart empty state honestly when data is empty, and bars when populated", () => {
    const emptyHtml = renderToStaticMarkup(
      <BarChart data={[]} ariaLabel="Department load" />,
    );
    expect(emptyHtml).toContain("No chart data available");

    const dataHtml = renderToStaticMarkup(
      <BarChart
        data={[
          { label: "Cardiology", value: 4, hint: "active" },
          { label: "General Medicine", value: 8 },
        ]}
        ariaLabel="Department load"
      />,
    );
    expect(dataHtml).toContain("Cardiology");
    expect(dataHtml).toContain("8 visits");
  });

  it("renders Skeleton and EmptyState", () => {
    const html = renderToStaticMarkup(
      <div>
        <Skeleton className="h-6 w-32" />
        <EmptyState title="No appointments" description="Waiting for bookings." />
      </div>,
    );
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain("No appointments");
  });

  it("renders AudioWaveform deterministically with GPU scaleY transforms", () => {
    const html = renderToStaticMarkup(<AudioWaveform active={true} barCount={10} />);
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain("scaleY(0.22)");
    expect(html).not.toContain("transition-all");
  });
});
