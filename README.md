# Cognix AI Server

A FastAPI-based AI server for the Cognix application.
User sends a request through chat -> AI ingest information and finds previous context -> Generates tasks for coder agents to work on -> Test Code in a Docker environment -> Push new code to user app which updates in their dev preview. -> User can publish their app to production environment if they wish with a click of a button.

## Setup

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Setup pre-commit hooks
```bash
pip install pre-commit
pre-commit install
```

## Running the Server

Start the server with uvicorn:
```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The server will be available at:
- **API Base URL**: `http://localhost:8000`
- **API Documentation**: `http://localhost:8000/docs`
- **Alternative Docs**: `http://localhost:8000/redoc`

## API Endpoints

### Root Endpoint
- **GET** `/` - Health check endpoint

### Builder AI Endpoints
- **POST** `/api/builder/user-message` - Send user message to Builder AI
- **POST** `/api/builder/generate-code` - Generate code using Builder AI

## Testing the API

### Using the Test Script
Run the included test script:
```bash
python test_api.py
```

### Using curl
```bash
# Test root endpoint
curl http://localhost:8000/

# Test user message endpoint
curl -X POST http://localhost:8000/api/builder/user-message \
  -H "Content-Type: application/json" \
  -d '{"message": "Hello AI!", "user_id": "test_user"}'

# Test code generation endpoint
curl -X POST http://localhost:8000/api/builder/generate-code \
  -H "Content-Type: application/json" \
  -d '{"message": "Create a React component", "user_id": "test_user"}'
```

### From NextJS Backend

In your NextJS backend, you can make requests like this:

```javascript
// Example API call from NextJS
const response = await fetch('http://localhost:8000/api/builder/user-message', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
  },
  body: JSON.stringify({
    message: 'Hello from NextJS!',
    user_id: 'user123',
    session_id: 'session456'
  })
});

const data = await response.json();
console.log(data);
```

## Production EC2 instance
Currently we copy over files directly to the ubuntu instance and use docker compose to build the docker image that will be hosted on
cognix-fastapi-app on the ubuntu instance. Docker is already installed and enabled on the instance. 

### Useful commands

##### Stream log output from the fastapi server
```
sudo docker logs -f fastapi_app
```

#### Starting and stopping the container running the fastapi server
```
sudo docker start fastapi_app
sudo docker stop fastapi_app
```


### Connecting to instance through ssh
NOTE: Host IP changes each time instance is stopped and started
```
ssh -i path/to/ssh-private-key ubuntu@<HOST:IP>
```

### Nginx Reverse Proxy
We use Nginx to reroute traffic to the port the container of the fastapi app is hosting on, you can find the config 
for this fastapi app here:
```
sudo nano /etc/nginx/sites-available/ai-fastapi-ec2.cognix.live
```
- For builder agent stream route, proxy buffer has to be turned off so data yielded is flushed immediately from the buffer. 

After editing nginx config, run test and rebuild nginx:
```
sudo nginx -t
sudo systemctl restart nginx
```


#### Security Group
Inbound rules are currently set so anywhere can ssh into the EC2 instance as we want to allow Github actions to run ssh commands on the instance. However Github repo for cognix-ai-server has a ssh key generated and part of authorized keys on the EC2 instance. 
Additionally ran these commands to lock the .ssh and authorized key files and folder so only owner (me) can modify it
```
chmod 700 ~/.ssh 
chmod 600 ~/.ssh/authorized_keys
```

### Deployment flow
Generally the deployment is automated but there are some cases we need to be aware of.

### Dependencies
Run this to update requirements.txt as we use that to install dependencies on EC2 
```
pip freeze > requirements.txt
```
We use python 3.13.9

IMPORTANT, seems builds are failing due to pywin32/pypiwin32 package as we host on ubuntu which is Linux OS, so remove it and it builds. However we need it for local dev for windows computers to find docker daemon. 


### Updating .env file to production instance
If we ever need to update .env file on the production instance, we can copy over the entire file like below
```
scp -i path/to/ssh-key .env ubuntu@<HOST:IP>:~/cognix-fastapi-app/.env
```
or manually add the new .env variable like so, this appends it to the file. 
```
cd ~/cognix-fastapi-app
echo "ENV=production" >> .env
```

## Request/Response Format

### ChatRequest
```json
{
  "message": "string",
  "user_id": "string (optional)",
  "session_id": "string (optional)",
  "context": "object (optional)"
}
```

### ChatResponse
```json
{
  "message": "string",
  "success": "boolean",
  "error": "string (optional)",
  "metadata": "object (optional)"
}
```

## User's App on Dokku server hosted on Digital Ocean


## Development

The server uses FastAPI with automatic API documentation. Visit `http://localhost:8000/docs` to see the interactive API documentation where you can test endpoints directly. 