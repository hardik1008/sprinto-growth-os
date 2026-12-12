import {
  BarChart3, Building2, CalendarClock, FileCheck2, FlaskConical, Gauge, History, Inbox, Layers, Plug, Repeat, Settings, Users,
} from "lucide-react";

export const NAV = [
  { group: "Operate", items: [
    { href: "/", label: "Command Centre", icon: Gauge },
    { href: "/campaigns", label: "Campaigns", icon: Layers },
    { href: "/companies", label: "Company Intelligence", icon: Building2 },
    { href: "/decision-makers", label: "Decision Makers", icon: Users },
    { href: "/review", label: "Review Studio", icon: FileCheck2 },
  ]},
  { group: "Engage", items: [
    { href: "/conversations", label: "Conversations", icon: Inbox },
    { href: "/follow-ups", label: "Follow-ups", icon: Repeat },
    { href: "/meetings", label: "Meetings", icon: CalendarClock },
  ]},
  { group: "Improve & govern", items: [
    { href: "/analytics", label: "Analytics", icon: BarChart3 },
    { href: "/learning", label: "Learning Lab", icon: FlaskConical },
    { href: "/integrations", label: "Integrations", icon: Plug },
    { href: "/audit", label: "Audit Trail", icon: History },
    { href: "/settings", label: "Settings", icon: Settings },
  ]},
] as const;
