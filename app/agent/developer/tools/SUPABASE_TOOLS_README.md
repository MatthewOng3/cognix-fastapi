# Supabase Tools for Developer Agent

This document describes the Supabase integration tools available for the developer agent.

## Overview

The Supabase tools provide functionality to:
- Check Supabase connection status
- Create and manage SQL migration scripts
- Execute database migrations
- List available migrations

## Prerequisites

1. **Supabase Project**: You need a Supabase project with proper credentials
2. **Environment Variables**: Set the following environment variables:
   - `SUPABASE_URL`: Your Supabase project URL (e.g., https://your-project.supabase.co)
   - `SUPABASE_SERVICE_KEY`: Your service role key (found in Project Settings > API)
3. **Dependencies**: The `supabase-py` package must be installed

## Available Tools

### 1. `check_supabase_status`

Checks if Supabase is properly configured and connected.

**Returns**: Status message indicating connection status or configuration requirements.

**Example**:
```python
check_supabase_status(config)
```

### 2. `create_supabase_migration`

Creates a new SQL migration script in the `supabase/migrations` directory.

**Parameters**:
- `migration_name`: Name for the migration (e.g., 'create_users_table')
- `sql_content`: The SQL content for the migration
- `config`: Runtime configuration containing RepoManager

**Returns**: Success message with file path and migration content.

**Example**:
```python
create_supabase_migration(
    migration_name="create_users_table",
    sql_content="""
    CREATE TABLE IF NOT EXISTS users (
        id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
        email VARCHAR(255) UNIQUE NOT NULL,
        name VARCHAR(255),
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    config=config
)
```

### 3. `edit_supabase_migration`

Edits an existing migration script.

**Parameters**:
- `migration_file`: Path to the migration file
- `new_sql_content`: The new SQL content
- `config`: Runtime configuration containing RepoManager

**Returns**: Success message with updated file path and content.

**Example**:
```python
edit_supabase_migration(
    migration_file="supabase/migrations/20241201120000_create_users_table.sql",
    new_sql_content="-- Updated migration content",
    config=config
)
```

### 4. `run_supabase_migrations`

Executes all pending migrations in the `supabase/migrations` directory.

**Parameters**:
- `config`: Runtime configuration containing RepoManager

**Returns**: Summary of migration execution results.

**Example**:
```python
run_supabase_migrations(config)
```

### 5. `list_supabase_migrations`

Lists all available migration files.

**Parameters**:
- `config`: Runtime configuration containing RepoManager

**Returns**: List of available migration files.

**Example**:
```python
list_supabase_migrations(config)
```

## File Structure

Migrations are stored in the `supabase/migrations` directory with the following naming convention:
```
supabase/migrations/
├── 20241201120000_create_users_table.sql
├── 20241201120001_add_user_profiles.sql
└── 20241201120002_create_posts_table.sql
```

Each migration file is prefixed with a timestamp to ensure proper ordering.

## Migration Best Practices

1. **Atomic Changes**: Each migration should make a single, atomic change to the database
2. **Descriptive Names**: Use clear, descriptive names for migration files
3. **Testing**: Test migrations in a development environment before running in production
4. **Rollback**: Consider how to rollback changes if needed
5. **Documentation**: Include comments in SQL files explaining the purpose of the migration

## Error Handling

The tools include comprehensive error handling:
- Connection validation before operations
- File existence checks
- Graceful fallbacks for different execution methods
- Detailed error messages for troubleshooting

## Security Considerations

- **Service Key**: The service role key has full database access - use with caution
- **Environment Variables**: Never commit credentials to version control
- **Production Use**: Consider using Supabase CLI for production migrations
- **Access Control**: Ensure only authorized users can execute migrations

## Troubleshooting

### Common Issues

1. **"Supabase is not configured"**
   - Check that `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` are set
   - Verify the values are correct

2. **"Connection failed"**
   - Verify your Supabase project is active
   - Check that the service key has the correct permissions
   - Ensure your IP is not blocked by Supabase

3. **"Migration execution failed"**
   - Check the SQL syntax in your migration files
   - Verify that the SQL is compatible with your Supabase version
   - Check Supabase logs for detailed error information

### Getting Help

- Check Supabase documentation: https://supabase.com/docs
- Review Supabase migration best practices
- Check the Supabase dashboard for error logs
- Verify your database schema and permissions
