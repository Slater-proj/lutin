<script lang="ts" module>
  // The icons of the interface: Lucide outlines (ADR 0058), imported one by one so that only these are in the build. The names are Lutin's own: a screen
  // says what the icon stands for, and this table alone knows which drawing that is. Always decorative: the text next to an icon (visible, or hidden for
  // screen readers only) says what the control does.
  import ArrowDown from "@lucide/svelte/icons/arrow-down";
  import ArrowUp from "@lucide/svelte/icons/arrow-up";
  import Bell from "@lucide/svelte/icons/bell";
  import Bot from "@lucide/svelte/icons/bot";
  import Brain from "@lucide/svelte/icons/brain";
  import Check from "@lucide/svelte/icons/check";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import ChevronRight from "@lucide/svelte/icons/chevron-right";
  import ChevronUp from "@lucide/svelte/icons/chevron-up";
  import Cloud from "@lucide/svelte/icons/cloud";
  import Cpu from "@lucide/svelte/icons/cpu";
  import Ellipsis from "@lucide/svelte/icons/ellipsis";
  import EyeOff from "@lucide/svelte/icons/eye-off";
  import FileText from "@lucide/svelte/icons/file-text";
  import Folder from "@lucide/svelte/icons/folder";
  import History from "@lucide/svelte/icons/history";
  import Map from "@lucide/svelte/icons/map";
  import Sliders from "@lucide/svelte/icons/sliders-horizontal";
  import Menu from "@lucide/svelte/icons/menu";
  import MessageSquare from "@lucide/svelte/icons/message-square";
  import Mic from "@lucide/svelte/icons/mic";
  import Monitor from "@lucide/svelte/icons/monitor";
  import Moon from "@lucide/svelte/icons/moon";
  import Paperclip from "@lucide/svelte/icons/paperclip";
  import Pause from "@lucide/svelte/icons/pause";
  import Pencil from "@lucide/svelte/icons/pencil";
  import Pin from "@lucide/svelte/icons/pin";
  import Play from "@lucide/svelte/icons/play";
  import Plus from "@lucide/svelte/icons/plus";
  import Puzzle from "@lucide/svelte/icons/puzzle";
  import ScrollText from "@lucide/svelte/icons/scroll-text";
  import Search from "@lucide/svelte/icons/search";
  import Server from "@lucide/svelte/icons/server";
  import Settings from "@lucide/svelte/icons/settings";
  import ShieldCheck from "@lucide/svelte/icons/shield-check";
  import Square from "@lucide/svelte/icons/square";
  import Sun from "@lucide/svelte/icons/sun";
  import Timer from "@lucide/svelte/icons/timer";
  import Telescope from "@lucide/svelte/icons/telescope";
  import Trash2 from "@lucide/svelte/icons/trash-2";
  import BookOpen from "@lucide/svelte/icons/book-open";
  import GitBranch from "@lucide/svelte/icons/git-branch";
  import Hammer from "@lucide/svelte/icons/hammer";
  import LayoutDashboard from "@lucide/svelte/icons/layout-dashboard";
  import Lightbulb from "@lucide/svelte/icons/lightbulb";
  import AlignLeft from "@lucide/svelte/icons/align-left";
  import Ban from "@lucide/svelte/icons/ban";
  import Copy from "@lucide/svelte/icons/copy";
  import Crosshair from "@lucide/svelte/icons/crosshair";
  import Info from "@lucide/svelte/icons/info";
  import Link from "@lucide/svelte/icons/link";
  import List from "@lucide/svelte/icons/list";
  import RefreshCw from "@lucide/svelte/icons/refresh-cw";
  import Target from "@lucide/svelte/icons/target";
  import Undo2 from "@lucide/svelte/icons/undo-2";
  import Volume2 from "@lucide/svelte/icons/volume-2";
  import X from "@lucide/svelte/icons/x";
  import Code from "@lucide/svelte/icons/code";
  import Download from "@lucide/svelte/icons/download";
  import Eye from "@lucide/svelte/icons/eye";
  import Feather from "@lucide/svelte/icons/feather";
  import Flag from "@lucide/svelte/icons/flag";
  import Globe from "@lucide/svelte/icons/globe";
  import Sparkles from "@lucide/svelte/icons/sparkles";
  import SquareSlash from "@lucide/svelte/icons/square-slash";
  import Terminal from "@lucide/svelte/icons/terminal";
  import UserRound from "@lucide/svelte/icons/user-round";
  import Users from "@lucide/svelte/icons/users";

  const ICONS = {
    chat: MessageSquare,
    map: Map,
    style: Sliders,
    projects: Folder,
    memory: Brain,
    agents: Bot,
    automations: Timer,
    models: Cpu,
    machines: Server,
    extensions: Puzzle,
    settings: Settings,
    journal: ScrollText,
    light: Sun,
    dark: Moon,
    system: Monitor,
    plus: Plus,
    send: ArrowUp,
    stop: Square,
    trash: Trash2,
    menu: Menu,
    close: X,
    pencil: Pencil,
    pin: Pin,
    attach: Paperclip,
    file: FileText,
    down: ArrowDown,
    download: Download,
    private: EyeOff,
    search: Search,
    research: Telescope,
    chevron: ChevronDown,
    chevron_up: ChevronUp,
    right: ChevronRight,
    check: Check,
    more: Ellipsis,
    shield: ShieldCheck,
    cloud: Cloud,
    waiting: Bell,
    book: BookOpen,
    decision: Lightbulb,
    git: GitBranch,
    overview: LayoutDashboard,
    skill: Hammer,
    history: History,
    text: AlignLeft,
    revoke: Ban,
    copy: Copy,
    centre: Crosshair,
    info: Info,
    link: Link,
    list: List,
    redo: RefreshCw,
    focus: Target,
    undo: Undo2,
    code: Code,
    eye: Eye,
    write: Feather,
    flag: Flag,
    web: Globe,
    spark: Sparkles,
    slash: SquareSlash,
    terminal: Terminal,
    person: UserRound,
    team: Users,
    pause: Pause,
    play: Play,
    mic: Mic,
    aloud: Volume2,
  } as const;

  export type IconName = keyof typeof ICONS;
  export const ICON_NAMES = Object.keys(ICONS) as IconName[];
</script>

<script lang="ts">
  let { name, size = 20 }: { name: IconName; size?: number } = $props();
  const Drawing = $derived(ICONS[name]);
</script>

<span class="icon"><Drawing {size} strokeWidth={1.8} aria-hidden="true" focusable="false" /></span>

<style>
  .icon {
    display: inline-flex;
    flex: none;
  }
</style>
