 
def _indent_multiline(text: str, spaces: int) -> str:
    """Indent multiline text for clean formatting in prompts."""
    indent = " " * spaces
    return "\n".join(indent + line for line in text.split("\n"))

def escape_template_brackets(text: str) -> str:
    """Escape curly brackets to prevent template variable interpretation."""
    return text.replace("{", "{{").replace("}", "}}")

def get_clean_schema(model_class):
    lines = [f"class {model_class.__name__}(BaseModel):"]
    for field_name, field_info in model_class.model_fields.items():
        type_str = str(field_info.annotation).replace('typing.', '')
        if field_info.is_required():
            lines.append(f"    {field_name}: {type_str}")
        else:
            lines.append(f"    {field_name}: {type_str} = {field_info.default}")
    return "\n".join(lines)

def escape_template_brackets(text: str) -> str:
    """
    Escape curly braces to prevent LangChain template variable conflicts.
    
    Args:
        text: String that may contain { or }
        
    Returns:
        String with {{ and }} escaped
    """
    if not text:
        return ""
    return text.replace("{", "{{").replace("}", "}}")

def indent_multiline(text: str, indent_spaces: int = 6) -> str:
        """
        Indent each line of a multiline string.
        
        Args:
            text: Multiline string to indent
            indent_spaces: Number of spaces to indent each line
            
        Returns:
            Indented multiline string
        """
        if not text:
            return ""
        
        indent = " " * indent_spaces
        lines = text.split("\n")
        return "\n".join(f"{indent}{line}" for line in lines)