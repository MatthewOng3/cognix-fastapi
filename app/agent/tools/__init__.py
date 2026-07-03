from app.agent.builder.developer.tools.file_system_tools import (
    check_dependencies,
    create_file,
    delete_file,
    directory_exists,
    edit_file,
    file_exists,
    get_files,
    get_project_structure,
    get_seo_instructions,
    read_file,
    search_codebase,
    search_content,
    search_files,
    search_symbols,
    validate_code,
    get_impacted_files
)

from app.agent.builder.developer.tools.product_tools import get_product_document
from app.agent.builder.supervisor.tools.integration_llm_tools import check_integration
from app.agent.builder.supervisor.tools.supervisor_tools import generate_tasks
from app.agent.developer.tools.project_management_llm_tools import (
    ask_secrets,
    e2e_test,
    install_dependencies,
    install_dependencies_dokku
)
from app.agent.developer.tools.architecture_llm_tools import update_architecture
from app.agent.builder.developer.tools.supabase_llm_tools import (
    check_supabase_status,
    create_supabase_migration,
    edit_supabase_migration,
    list_supabase_migrations
)
from app.agent.developer.tools.supervisor_tools import (
    coder_agent,
    compile_code,
    planner_agent,
    progress_update,
    request_user_input,
)

ALL_TOOLS = [
    read_file,
    get_files,
    get_project_structure,
    search_codebase,
    search_files,
    search_content,
    search_symbols,
    create_file,
    edit_file,
    delete_file,
    validate_code,
    check_dependencies,
    #install_dependencies,
    install_dependencies_dokku,
    e2e_test,
    ask_secrets,
    directory_exists,
    file_exists,
    # check_supabase_status,
    create_supabase_migration,
    edit_supabase_migration,
    list_supabase_migrations,
    check_integration,
    progress_update,
    request_user_input,
    coder_agent,
    planner_agent,
    compile_code,
    get_impacted_files,
    update_architecture,
    get_seo_instructions,
    generate_tasks,
    get_product_document,
    get_impacted_files
]

NAME2TOOL = {tool.name: tool for tool in ALL_TOOLS}
