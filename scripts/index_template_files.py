# scripts/index_template_files.py
"""
Script to index template repository files to Pinecone.
Run this locally whenever you update the template repo.

Usage:
    python scripts/index_template_files.py index        # Full index (reads files)
    python scripts/index_template_files.py quick-index  # Quick index (hardcoded only)
    python scripts/index_template_files.py list         # List indexed files
    python scripts/index_template_files.py delete       # Delete all template files
    python scripts/index_template_files.py reindex      # Delete then re-index

Standard Next.js structure used here:
    src/app/            → Next.js routes ONLY (page.tsx, layout.tsx, api/, globals.css)
    src/components/     → All UI components (shadcn/ui primitives + custom)
    src/components/ui/  → shadcn/ui primitives
    src/hooks/          → Custom React hooks
    src/lib/            → Utilities and helpers (utils.ts, supabaseClient.ts, etc.)
    src/services/       → Backend wrappers / data access
    src/types/          → TypeScript type definitions
    src/middleware.ts   → Next.js middleware
"""

import os
import sys
from pathlib import Path
from typing import List, Dict

sys.path.append(str(Path(__file__).parent.parent))

from app.agent.developer.tools.vector_utils import extract_js_ts_metadata
from app.services.pinecone.types import FileMetadata
from app.services.pinecone.vector import vec_upsert_file_metadata, vec_delete_file_metadata, vec_search_file_metadata

# ═══════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════

TEMPLATE_NAMESPACE = "project_template_base_files"
TEMPLATE_PROJECT_ID = "project_template_namespace"
TEMPLATE_REPO_PATH = r"C:\Users\matth\Documents\CodingProjects\project-template"

SKIP_DIRS = {'.git', 'node_modules', '.next', 'dist', 'build', '.turbo', '__pycache__', '.vscode', 'supabase', 'dockerfile', '.dockerignore'}
SKIP_FILES = {'.DS_Store', '.env', '.env.local', '.gitignore', 'package-lock.json', 'pnpm-lock.yaml', 'package.json', '.dockerignore'}
INDEXABLE_EXTENSIONS = {'.ts', '.tsx', '.js', '.jsx', '.css', '.scss'}

# ═══════════════════════════════════════════════════════════════
# HARDCODED TEMPLATE METADATA
#
# Path conventions (standard Next.js):
#   src/app/            → routes only (layout, page, globals.css, api/)
#   src/components/     → all components including shadcn/ui
#   src/components/ui/  → shadcn/ui primitives
#   src/hooks/          → custom hooks
#   src/lib/            → utilities
# ═══════════════════════════════════════════════════════════════

HARDCODED_TEMPLATE_FILES: List[FileMetadata] = [

    # ─── Next.js Route Files (src/app/) ──────────────────────────────────────
    {
        "file_path": "src/app/layout.tsx",
        "purpose": "Root layout component providing HTML structure and global metadata for the Next.js application",
        "features": ["layout", "structure", "metadata"],
        "keywords": ["layout", "root", "html", "metadata", "nextjs", "app-router"],
        "defined_symbols": ["RootLayout", "metadata"],
        "dependencies": ["next", "./globals.css"],
    },
    {
        "file_path": "src/app/page.tsx",
        "purpose": "Home page component serving as the main landing page or dashboard of the application, currently just a placeholder",
        "features": ["homepage", "landing-page", "dashboard"],
        "keywords": ["home", "page", "landing", "index", "main", "root-page", "dashboard"],
        "defined_symbols": ["Home"],
        "dependencies": ["react"],
    },
    {
        "file_path": "src/app/globals.css",
        "purpose": "Global CSS styles and Tailwind directives for the entire application",
        "features": ["styling", "design-system"],
        "keywords": ["css", "styles", "global", "tailwind", "design"],
        "defined_symbols": [],
        "dependencies": [],
    },

    # ─── Hooks (src/hooks/) ───────────────────────────────────────────────────
    {
        "file_path": "src/hooks/use-mobile.ts",
        "purpose": "Custom hook that detects whether the current viewport is a mobile screen size using a media query listener",
        "features": ["responsive", "hooks", "mobile-detection"],
        "keywords": ["mobile", "responsive", "breakpoint", "media-query", "hook", "viewport", "use-mobile"],
        "defined_symbols": ["useIsMobile"],
        "dependencies": ["react"],
    },

    # ─── Custom App Components (src/components/) ──────────────────────────────
    {
        "file_path": "src/components/AppSidebar.tsx",
        "purpose": "Retractable sidebar navigation component with customizable tabs for project navigation and page routing",
        "features": ["navigation", "ui-components", "sidebar", "routing"],
        "keywords": ["sidebar", "navigation", "menu", "tabs", "routing", "dashboard", "project-nav"],
        "defined_symbols": ["AppSidebar", "navigationItems"],
        "dependencies": ["react", "next/navigation", "lucide-react", "@/components/ui/sidebar", "@/components/loading-overlay"],
    },
    {
        "file_path": "src/components/loading-overlay.tsx",
        "purpose": "Generic loading overlay component that displays a centered spinner with backdrop blur for loading states",
        "features": ["ui-components", "loading", "feedback"],
        "keywords": ["loading", "spinner", "overlay", "backdrop", "loader", "loading-state", "pending"],
        "defined_symbols": ["LoadingOverlay"],
        "dependencies": ["lucide-react"],
    },
    {
        "file_path": "src/components/AlertNotif.tsx",
        "purpose": "Alert notification system with context provider for displaying success, error, and info toast messages",
        "features": ["ui-components", "notifications", "feedback", "toast", "context"],
        "keywords": ["alert", "notification", "toast", "message", "success", "error", "info", "context", "provider"],
        "defined_symbols": ["AlertProvider", "useAlert", "AlertContext", "AlertState", "AlertContextProps", "AlertType"],
        "dependencies": ["react", "lucide-react"],
    },
    {
        "file_path": "src/components/UserDropdown.tsx",
        "purpose": "User profile dropdown component displayed in page headers, showing user info and a logout option via a ghost icon button trigger",
        "features": ["authentication", "navigation", "ui-components", "user-profile"],
        "keywords": ["user", "dropdown", "profile", "logout", "avatar", "header", "auth", "menu", "user-menu"],
        "defined_symbols": ["UserDropdown", "UserDropdownProps"],
        "dependencies": ["react", "lucide-react", "@/components/ui/button", "@/components/ui/dropdown-menu"],
    },
    # ─── shadcn/ui Primitives (src/components/ui/) ────────────────────────────
    {
        "file_path": "src/components/ui/accordion.tsx",
        "purpose": "Accordion UI component built using Radix primitives, providing collapsible sections with animated open and close states",
        "features": ["ui-components", "collapsible-content", "design-system", "radix"],
        "keywords": ["accordion", "toggle", "radix-ui", "expand", "collapse", "chevron-down", "animation"],
        "defined_symbols": ["Accordion", "AccordionItem", "AccordionTrigger", "AccordionContent"],
        "dependencies": ["react", "@radix-ui/react-accordion", "lucide-react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/alert.tsx",
        "purpose": "Alert component with variant styling support for default and destructive states using class-variance-authority",
        "features": ["ui-components", "design-system", "form-feedback", "variant-styling"],
        "keywords": ["alert", "notification", "message", "destructive", "feedback", "cva"],
        "defined_symbols": ["Alert", "AlertTitle", "AlertDescription", "alertVariants"],
        "dependencies": ["react", "class-variance-authority", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/alert-dialog.tsx",
        "purpose": "Modal-style alert dialog for critical confirmations using Radix primitives with custom overlay and animations",
        "features": ["ui-components", "modal-dialog", "confirmation-flow", "radix"],
        "keywords": ["alert-dialog", "modal", "dialog", "overlay", "confirm", "cancel", "trigger"],
        "defined_symbols": [
            "AlertDialog", "AlertDialogPortal", "AlertDialogOverlay", "AlertDialogTrigger",
            "AlertDialogContent", "AlertDialogHeader", "AlertDialogFooter", "AlertDialogTitle",
            "AlertDialogDescription", "AlertDialogAction", "AlertDialogCancel"
        ],
        "dependencies": ["react", "@radix-ui/react-alert-dialog", "@/lib/utils", "@/components/ui/button"],
    },
    {
        "file_path": "src/components/ui/avatar.tsx",
        "purpose": "Avatar component for displaying a user profile picture with fallback support when an image is unavailable",
        "features": ["ui-components", "identity-display", "design-system", "radix"],
        "keywords": ["avatar", "profile", "user image", "fallback", "radix-ui"],
        "defined_symbols": ["Avatar", "AvatarImage", "AvatarFallback"],
        "dependencies": ["react", "@radix-ui/react-avatar", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/badge.tsx",
        "purpose": "Small badge UI indicator supporting visual variants for secondary, destructive, and outline states",
        "features": ["ui-components", "design-system", "status-indicator", "variant-styling"],
        "keywords": ["badge", "label", "chip", "tag", "cva", "variant"],
        "defined_symbols": ["Badge", "badgeVariants", "BadgeProps"],
        "dependencies": ["react", "class-variance-authority", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/button.tsx",
        "purpose": "Reusable button component with variants for primary, secondary, destructive, ghost, link, and outline states",
        "features": ["ui-components", "design-system"],
        "keywords": ["button", "ui", "component", "click", "action", "cta", "shadcn", "variant"],
        "defined_symbols": ["Button", "ButtonProps", "buttonVariants"],
        "dependencies": ["react", "@radix-ui/react-slot", "class-variance-authority", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/card.tsx",
        "purpose": "Card layout container with header, footer, title, and content structure for visual grouping",
        "features": ["ui-components", "layout", "display-container", "design-system"],
        "keywords": ["card", "container", "header", "footer", "title", "description"],
        "defined_symbols": ["Card", "CardHeader", "CardFooter", "CardTitle", "CardDescription", "CardContent"],
        "dependencies": ["react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/checkbox.tsx",
        "purpose": "Checkbox component with Radix and accessible focus/checked state styling",
        "features": ["ui-components", "form-input", "accessibility", "radix"],
        "keywords": ["checkbox", "form control", "checkmark", "toggle", "input", "a11y"],
        "defined_symbols": ["Checkbox"],
        "dependencies": ["react", "@radix-ui/react-checkbox", "lucide-react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/dialog.tsx",
        "purpose": "A modal dialog system with overlay, focus trapping, and animated entrance via Radix UI",
        "features": ["modal", "dialog", "overlay", "portal", "accessibility", "animation"],
        "keywords": ["popup", "modal window", "user interaction", "overlay", "confirmation", "dialog"],
        "defined_symbols": [
            "Dialog", "DialogTrigger", "DialogPortal", "DialogClose", "DialogOverlay",
            "DialogContent", "DialogHeader", "DialogFooter", "DialogTitle", "DialogDescription"
        ],
        "dependencies": ["react", "@radix-ui/react-dialog", "lucide-react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/dropdown-menu.tsx",
        "purpose": "A dropdown menu system with submenu and item selection functionality including checkbox and radio behaviors",
        "features": ["dropdown", "submenu", "selection", "context-menu", "shortcut-labels", "animation"],
        "keywords": ["menu", "dropdown", "hover menu", "select list", "context actions"],
        "defined_symbols": [
            "DropdownMenu", "DropdownMenuTrigger", "DropdownMenuGroup", "DropdownMenuPortal",
            "DropdownMenuSub", "DropdownMenuRadioGroup", "DropdownMenuSubTrigger",
            "DropdownMenuSubContent", "DropdownMenuContent", "DropdownMenuItem",
            "DropdownMenuCheckboxItem", "DropdownMenuRadioItem", "DropdownMenuLabel",
            "DropdownMenuSeparator", "DropdownMenuShortcut"
        ],
        "dependencies": ["react", "@radix-ui/react-dropdown-menu", "lucide-react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/form.tsx",
        "purpose": "Comprehensive form management component system built on react-hook-form for handling form state, validation, and error messages",
        "features": ["form-management", "validation", "accessibility", "react-hook-form", "error-handling"],
        "keywords": [
            "form", "react-hook-form", "validation", "error handling", "FormProvider",
            "Controller", "form state", "accessibility", "ARIA", "type-safe forms", "input validation"
        ],
        "defined_symbols": [
            "Form", "FormField", "FormItem", "FormLabel", "FormControl",
            "FormMessage", "useFormField", "FormFieldContext", "FormFieldContextValue"
        ],
        "dependencies": ["react", "react-hook-form", "@radix-ui/react-slot", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/input.tsx",
        "purpose": "Input component for text fields and form inputs with consistent styling and focus/disabled states",
        "features": ["ui-components", "design-system", "forms"],
        "keywords": ["input", "textfield", "form", "ui", "component", "shadcn"],
        "defined_symbols": ["Input"],
        "dependencies": ["react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/label.tsx",
        "purpose": "Label component for form fields with accessibility support via Radix UI",
        "features": ["ui-components", "design-system", "forms", "accessibility"],
        "keywords": ["label", "form", "accessibility", "ui", "component", "shadcn"],
        "defined_symbols": ["Label"],
        "dependencies": ["react", "@radix-ui/react-label", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/menubar.tsx",
        "purpose": "A persistent navigation bar with hierarchical menu items, supporting keyboard shortcuts and selection behavior",
        "features": ["menubar", "submenu navigation", "keyboard shortcuts", "selection", "accessibility"],
        "keywords": ["menu bar", "app navigation", "dropdown menu", "commands", "actions"],
        "defined_symbols": [
            "Menubar", "MenubarMenu", "MenubarTrigger", "MenubarContent", "MenubarItem",
            "MenubarSeparator", "MenubarLabel", "MenubarCheckboxItem", "MenubarRadioGroup",
            "MenubarRadioItem", "MenubarPortal", "MenubarSubContent", "MenubarSubTrigger",
            "MenubarGroup", "MenubarSub", "MenubarShortcut"
        ],
        "dependencies": ["react", "@radix-ui/react-menubar", "lucide-react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/navigation-menu.tsx",
        "purpose": "Responsive navigation menu with dropdown content, animated viewport, and hierarchical navigation support",
        "features": ["ui-components", "navigation", "menus", "radix", "animation"],
        "keywords": ["navigation menu", "dropdown", "navbar", "viewport", "indicator", "cva", "menu trigger"],
        "defined_symbols": [
            "navigationMenuTriggerStyle", "NavigationMenu", "NavigationMenuList",
            "NavigationMenuItem", "NavigationMenuContent", "NavigationMenuTrigger",
            "NavigationMenuLink", "NavigationMenuIndicator", "NavigationMenuViewport"
        ],
        "dependencies": ["react", "@radix-ui/react-navigation-menu", "class-variance-authority", "lucide-react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/pagination.tsx",
        "purpose": "Pagination navigation UI including numbered links, previous/next controls, and ellipsis handling for long lists",
        "features": ["page navigation", "active state styling", "icon controls", "screen-reader label support"],
        "keywords": ["pagination", "page selector", "next page", "previous page", "data navigation"],
        "defined_symbols": [
            "Pagination", "PaginationContent", "PaginationItem", "PaginationLink",
            "PaginationPrevious", "PaginationNext", "PaginationEllipsis"
        ],
        "dependencies": ["react", "lucide-react", "@/components/ui/button", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/select.tsx",
        "purpose": "Accessible dropdown select component built on Radix UI primitives with custom styling and animations",
        "features": ["keyboard-navigation", "portal-rendering", "scroll-buttons", "animations", "accessibility"],
        "keywords": [
            "select", "dropdown", "combobox", "Radix UI", "accessible select",
            "form control", "keyboard navigation", "portal", "animations", "option picker"
        ],
        "defined_symbols": [
            "Select", "SelectGroup", "SelectValue", "SelectTrigger", "SelectContent",
            "SelectLabel", "SelectItem", "SelectSeparator", "SelectScrollUpButton", "SelectScrollDownButton"
        ],
        "dependencies": ["react", "@radix-ui/react-select", "lucide-react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/separator.tsx",
        "purpose": "Visual divider to separate sections of content horizontally or vertically",
        "features": ["orientation variants", "decorative accessibility option"],
        "keywords": ["divider", "border line", "content separation", "separator"],
        "defined_symbols": ["Separator"],
        "dependencies": ["react", "@radix-ui/react-separator", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/sheet.tsx",
        "purpose": "Dismissible sliding panel for contextual menus, settings, or mobile navigation",
        "features": ["sliding drawer", "multiple side variants", "overlay with animation", "portal rendering"],
        "keywords": ["drawer", "side panel", "slide-out menu", "mobile navigation", "modal panel"],
        "defined_symbols": [
            "Sheet", "SheetTrigger", "SheetClose", "SheetPortal", "SheetOverlay",
            "SheetContent", "SheetHeader", "SheetFooter", "SheetTitle", "SheetDescription"
        ],
        "dependencies": ["react", "@radix-ui/react-dialog", "class-variance-authority", "lucide-react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/sidebar.tsx",
        "purpose": "Fully featured, collapsible, responsive sidebar layout system supporting mobile slide-out mode, icon-collapsed mode, grouping, menus, tooltips, and keyboard shortcut control",
        "features": [
            "expand-collapse", "mobile slide-out", "desktop animated width",
            "keyboard shortcut toggle", "context-shared state", "ARIA menus",
            "tooltip-on-collapsed", "menu actions badges skeletons", "inset layout"
        ],
        "keywords": ["sidebar", "drawer", "navigation", "layout system", "responsive UI", "menu groups", "collapsible navigation"],
        "defined_symbols": [
            "SidebarProvider", "Sidebar", "SidebarTrigger", "SidebarRail", "SidebarInset",
            "SidebarInput", "SidebarHeader", "SidebarFooter", "SidebarSeparator",
            "SidebarContent", "SidebarGroup", "SidebarGroupLabel", "SidebarGroupAction",
            "SidebarGroupContent", "SidebarMenu", "SidebarMenuItem", "SidebarMenuButton",
            "SidebarMenuAction", "SidebarMenuBadge", "SidebarMenuSkeleton"
        ],
        "dependencies": [
            "react", "@radix-ui/react-slot", "class-variance-authority", "lucide-react",
            "@/components/ui/button", "@/components/ui/input", "@/components/ui/sheet",
            "@/components/ui/skeleton", "@/components/ui/tooltip", "@/components/ui/separator",
            "@/hooks/use-mobile", "@/lib/utils"
        ],
    },
    {
        "file_path": "src/components/ui/skeleton.tsx",
        "purpose": "Lightweight skeleton loading placeholder component with animated pulse effect for UI elements",
        "features": ["loading-state", "placeholder", "animation"],
        "keywords": ["skeleton", "loading", "placeholder", "UI component", "react", "animation", "pulse"],
        "defined_symbols": ["Skeleton"],
        "dependencies": ["react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/textarea.tsx",
        "purpose": "Reusable textarea component with consistent styling and focus/disabled states for forms",
        "features": ["form-input", "ui-components", "accessibility"],
        "keywords": ["textarea", "form", "input", "UI component", "react", "forwardRef", "styled"],
        "defined_symbols": ["Textarea", "TextareaProps"],
        "dependencies": ["react", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/toast.tsx",
        "purpose": "Toast notification component for displaying temporary messages and alerts",
        "features": ["ui-components", "notifications", "feedback"],
        "keywords": ["toast", "notification", "alert", "message", "ui", "component", "shadcn"],
        "defined_symbols": ["Toast", "ToastAction", "ToastProvider", "ToastViewport", "useToast"],
        "dependencies": ["react", "@radix-ui/react-toast", "@/lib/utils"],
    },
    {
        "file_path": "src/components/ui/tooltip.tsx",
        "purpose": "Tooltip component built on Radix UI for displaying contextual information on hover",
        "features": ["ui-components", "accessibility", "contextual-info", "radix"],
        "keywords": ["tooltip", "hover", "popover", "hint", "radix-ui", "context"],
        "defined_symbols": ["Tooltip", "TooltipTrigger", "TooltipContent", "TooltipProvider"],
        "dependencies": ["react", "@radix-ui/react-tooltip", "@/lib/utils"],
    },

    # ─── Utilities (src/lib/) ─────────────────────────────────────────────────
    {
        "file_path": "src/lib/utils.ts",
        "purpose": "Utility functions for common operations like class name merging with Tailwind support",
        "features": ["utilities", "helpers"],
        "keywords": ["util", "helper", "lib", "cn", "classnames", "tailwind", "clsx", "merge"],
        "defined_symbols": ["cn"],
        "dependencies": ["clsx", "tailwind-merge"],
    },
    # ─── Providers (src/providers/) ──────────────────────────────────────────────
    {
        "file_path": "src/providers/QueryProvider.tsx",
        "purpose": "React Query client provider that wraps the application with QueryClientProvider, enabling data fetching, caching, and synchronization throughout the component tree",
        "features": ["data-fetching", "caching", "react-query", "provider"],
        "keywords": ["react-query", "QueryClient", "QueryClientProvider", "provider", "tanstack", "data-fetching", "cache"],
        "defined_symbols": ["QueryProvider"],
        "dependencies": ["react", "@tanstack/react-query"],
    },
]

# ═══════════════════════════════════════════════════════════════
# TEMPLATE METADATA CONFIG (for dynamic file reading)
# ═══════════════════════════════════════════════════════════════

TEMPLATE_METADATA_CONFIG = {
    "src/app/layout.tsx": {
        "purpose": "Root layout component providing HTML structure and global metadata for the Next.js application",
        "features": ["layout", "structure", "metadata"],
        "keywords": ["layout", "root", "html", "metadata", "nextjs", "app-router"],
    },
    "src/app/page.tsx": {
        "purpose": "Home page component serving as the main landing page or dashboard of the application",
        "features": ["homepage", "landing-page", "dashboard"],
        "keywords": ["home", "page", "landing", "index", "main", "root-page", "dashboard"],
    },
    "src/app/globals.css": {
        "purpose": "Global CSS styles and Tailwind directives for the entire application",
        "features": ["styling", "design-system"],
        "keywords": ["css", "styles", "global", "tailwind", "design"],
    },
    "src/hooks/use-mobile.ts": {
        "purpose": "Custom hook that detects whether the current viewport is a mobile screen size",
        "features": ["responsive", "hooks", "mobile-detection"],
        "keywords": ["mobile", "responsive", "breakpoint", "media-query", "hook", "viewport"],
    },
    "src/lib/utils.ts": {
        "purpose": "Utility functions for common operations like class name merging with Tailwind support",
        "features": ["utilities", "helpers"],
        "keywords": ["util", "helper", "lib", "cn", "classnames", "tailwind", "clsx", "merge"],
    },
}


def get_semantic_metadata(file_path: str) -> Dict:
    """Get predefined metadata or generate sensible defaults."""
    normalized_path = file_path.replace('\\', '/')

    if normalized_path in TEMPLATE_METADATA_CONFIG:
        return TEMPLATE_METADATA_CONFIG[normalized_path]

    path_parts = normalized_path.split('/')
    file_name = path_parts[-1]

    if '/components/ui/' in normalized_path:
        component_name = file_name.replace('.tsx', '').replace('.jsx', '').replace('.ts', '')
        return {
            "purpose": f"shadcn/ui {component_name} primitive component",
            "features": ["ui-components", "design-system"],
            "keywords": ["component", "ui", "shadcn", component_name.lower()],
        }
    elif '/components/' in normalized_path:
        component_name = file_name.replace('.tsx', '').replace('.jsx', '').replace('.ts', '')
        return {
            "purpose": f"Reusable {component_name} component for the application UI",
            "features": ["ui-components"],
            "keywords": ["component", "ui", component_name.lower()],
        }
    elif '/app/' in normalized_path and 'page.' in file_name:
        route_parts = [p for p in path_parts if p not in ['src', 'app'] and not p.startswith('page.')]
        route_path = '/'.join(route_parts)
        return {
            "purpose": f"Page component for the /{route_path} route",
            "features": ["pages", "routing"],
            "keywords": ["page", "route", route_path] if route_path else ["page", "home"],
        }
    elif '/app/api/' in normalized_path and 'route.' in file_name:
        api_parts = [p for p in path_parts if p not in ['src', 'app', 'api'] and not p.startswith('route.')]
        api_path = '/'.join(api_parts)
        return {
            "purpose": f"API route handler for /api/{api_path}",
            "features": ["api", "backend"],
            "keywords": ["api", "endpoint", "route", api_path] if api_path else ["api", "endpoint"],
        }
    elif '/lib/' in normalized_path:
        util_name = file_name.replace('.ts', '').replace('.tsx', '')
        return {
            "purpose": f"Utility functions and helpers for {util_name}",
            "features": ["utilities", "helpers"],
            "keywords": ["util", "helper", "lib", util_name],
        }
    elif '/hooks/' in normalized_path:
        hook_name = file_name.replace('.ts', '').replace('.tsx', '')
        return {
            "purpose": f"Custom React hook for {hook_name}",
            "features": ["hooks"],
            "keywords": ["hook", "react", hook_name],
        }
    elif '/actions/' in normalized_path:
        return {
            "purpose": "Server action for handling server-side operations",
            "features": ["server-actions", "backend"],
            "keywords": ["server-action", "server", "action"],
        }
    elif normalized_path.endswith('.css') or normalized_path.endswith('.scss'):
        return {
            "purpose": f"Stylesheet for {file_name.replace('.css', '').replace('.scss', '')}",
            "features": ["styling"],
            "keywords": ["css", "styles", "stylesheet"],
        }
    else:
        return {
            "purpose": f"Template file for {file_name}",
            "features": ["template"],
            "keywords": [p for p in path_parts if p] + [file_name.replace('.', '_')],
        }


def walk_template_directory(base_path: str) -> List[Dict]:
    """Walk through template directory and collect all indexable files."""
    files_to_index = []
    base_path = Path(base_path)

    if not base_path.exists():
        print(f"❌ ERROR: Template path does not exist: {base_path}")
        sys.exit(1)

    print(f"   Scanning: {base_path}")

    for root, dirs, files in os.walk(base_path):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]

        for file in files:
            if file in SKIP_FILES:
                continue
            file_ext = Path(file).suffix
            if file_ext not in INDEXABLE_EXTENSIONS:
                continue

            full_path = Path(root) / file
            relative_path = str(full_path.relative_to(base_path)).replace('\\', '/')

            try:
                with open(full_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                files_to_index.append({'file_path': relative_path, 'content': content})
            except Exception as e:
                print(f"   [Warning] Could not read {relative_path}: {e}")

    return files_to_index


def create_template_metadata(file_path: str, content: str) -> FileMetadata:
    """Create FileMetadata combining semantic + technical metadata."""
    semantic = get_semantic_metadata(file_path)
    technical = extract_js_ts_metadata(file_path, content)
    return {
        "file_path": file_path,
        "purpose": semantic["purpose"],
        "features": semantic["features"],
        "keywords": semantic["keywords"],
        "defined_symbols": technical.get("defined_symbols", []),
        "dependencies": technical.get("dependencies", []),
    }


def quick_index_template_files():
    """Quick index using ONLY hardcoded template files (no disk reads)."""
    print("=" * 70)
    print("QUICK INDEXING HARDCODED TEMPLATE FILES TO PINECONE")
    print("=" * 70)
    print(f"Namespace: {TEMPLATE_NAMESPACE}")
    print(f"Project ID: {TEMPLATE_PROJECT_ID}")
    print(f"\n📝 Indexing {len(HARDCODED_TEMPLATE_FILES)} hardcoded files\n")

    for i, f in enumerate(HARDCODED_TEMPLATE_FILES, 1):
        print(f"   {i}. {f['file_path']}")

    print("\n☁️  Upserting to Pinecone...")
    try:
        success = vec_upsert_file_metadata(
            project_id=TEMPLATE_PROJECT_ID,
            user_id=TEMPLATE_NAMESPACE,
            metadata_list=HARDCODED_TEMPLATE_FILES
        )
        if success:
            print(f"   ✅ Successfully indexed {len(HARDCODED_TEMPLATE_FILES)} files!")
        else:
            print("   ❌ Indexing failed")
            return False
    except Exception as e:
        print(f"   ❌ Error: {e}")
        import traceback; traceback.print_exc()
        return False

    print("\n" + "=" * 70)
    print("✅ QUICK INDEXING COMPLETE")
    print("=" * 70)
    print("\nVerify: python scripts/index_template_files.py list")
    return True


def index_template_files():
    """Full index — reads all files from template directory on disk."""
    print("=" * 70)
    print("FULL INDEXING TEMPLATE FILES TO PINECONE")
    print("=" * 70)
    print(f"Template Path: {TEMPLATE_REPO_PATH}")
    print(f"Namespace:     {TEMPLATE_NAMESPACE}")
    print(f"Project ID:    {TEMPLATE_PROJECT_ID}\n")

    print("📁 Scanning template directory...")
    files = walk_template_directory(TEMPLATE_REPO_PATH)
    print(f"   ✓ Found {len(files)} files\n")

    if not files:
        print("❌ No files found. Check TEMPLATE_REPO_PATH.")
        return False

    print("🔍 Extracting metadata...")
    metadata_list: List[FileMetadata] = []
    file_contents: Dict[str, str] = {}
    for i, file_data in enumerate(files, 1):
        print(f"   [{i}/{len(files)}] {file_data['file_path']}")
        try:
            metadata_list.append(create_template_metadata(file_data['file_path'], file_data['content']))
            file_contents[file_data["file_path"]] = file_data["content"]
        except Exception as e:
            print(f"      ❌ Error: {e}")

    print(f"   ✓ Extracted metadata for {len(metadata_list)} files\n")
    print("☁️  Upserting to Pinecone...")

    try:
        success = vec_upsert_file_metadata(
            project_id=TEMPLATE_PROJECT_ID,
            user_id=TEMPLATE_NAMESPACE,
            metadata_list=metadata_list,
            file_contents=file_contents,
        )
        if success:
            print(f"   ✅ Successfully indexed {len(metadata_list)} files!")
        else:
            print("   ❌ Indexing failed")
            return False
    except Exception as e:
        print(f"   ❌ Error: {e}")
        import traceback; traceback.print_exc()
        return False

    print("\n" + "=" * 70)
    print("✅ FULL INDEXING COMPLETE")
    print("=" * 70)
    return True


def list_indexed_template_files():
    """List all currently indexed template files."""
    print("=" * 70)
    print("FETCHING INDEXED TEMPLATE FILES")
    print("=" * 70)

    try:
        results = vec_search_file_metadata(
            user_id=TEMPLATE_NAMESPACE,
            project_id=TEMPLATE_PROJECT_ID,
            search_text="",
            top_k=1000
        )

        print(f"📋 Currently Indexed: {len(results)} files\n")

        if not results:
            print("⚠️  No template files found.")
            print("   Run: python scripts/index_template_files.py quick-index")
            return

        for i, result in enumerate(results, 1):
            print(f"{i}. {result['file_path']}")
            print(f"   Purpose:  {result.get('purpose', 'N/A')}")
            print(f"   Features: {', '.join(result.get('features', []))}")
            symbols = result.get('defined_symbols', [])
            if symbols:
                print(f"   Symbols:  {', '.join(symbols)[:80]}")
            print()

        print("=" * 70)

    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback; traceback.print_exc()


def delete_all_template_files():
    """Delete all template files from Pinecone."""
    print("=" * 70)
    print("⚠️  DELETE ALL TEMPLATE FILES")
    print("=" * 70)
    print(f"Namespace: {TEMPLATE_NAMESPACE}\n")
    print("⚠️  WARNING: This cannot be undone.\n")

    if input("Type 'DELETE' (all caps) to confirm: ") != "DELETE":
        print("❌ Cancelled.")
        return

    print("\n🗑️  Deleting...")

    try:
        results = vec_search_file_metadata(
            user_id=TEMPLATE_NAMESPACE,
            project_id=TEMPLATE_PROJECT_ID,
            search_text="",
            top_k=1000
        )

        if not results:
            print("   ℹ️  No files found to delete.")
            return

        ids_to_delete = [f"{TEMPLATE_PROJECT_ID}_{r['file_path']}" for r in results]
        success = vec_delete_file_metadata(user_id=TEMPLATE_NAMESPACE, ids=ids_to_delete)

        if success:
            print(f"   ✅ Deleted {len(ids_to_delete)} files")
        else:
            print("   ❌ Deletion failed")

    except Exception as e:
        print(f"   ❌ Error: {e}")
        import traceback; traceback.print_exc()

    print("\n" + "=" * 70)


# ═══════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Manage template file indexing in Pinecone",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/index_template_files.py quick-index  # Fast: hardcoded files only
  python scripts/index_template_files.py index        # Full: reads all files from disk
  python scripts/index_template_files.py list         # List what's currently indexed
  python scripts/index_template_files.py delete       # Delete all template entries
  python scripts/index_template_files.py reindex      # Delete + full re-index
        """
    )
    parser.add_argument('action', choices=['index', 'quick-index', 'list', 'delete', 'reindex'])
    args = parser.parse_args()

    if args.action == 'quick-index':
        quick_index_template_files()
    elif args.action == 'index':
        index_template_files()
    elif args.action == 'list':
        list_indexed_template_files()
    elif args.action == 'delete':
        delete_all_template_files()
    elif args.action == 'reindex':
        print("🔄 RE-INDEXING TEMPLATE FILES\n")
        delete_all_template_files()
        print()
        index_template_files()
