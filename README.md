# AI-Powered Sales Enquiry & Lead Management System

An AI-powered sales enquiry management application developed for Maharshi Udyog. The system helps organize customer enquiries, assign leads to the appropriate teams, manage follow-ups, and track communication with potential customers.

## Features

### 1. Enquiry Management
- Capture and store customer enquiries.
- Extract important customer information.
- Identify the required machine or product.
- Categorize enquiries and assign priority.

### 2. Team Assignment
- Assign enquiries to the appropriate team.
- Supported teams:
  - Sales
  - Spare Parts
  - Service
  - Technical
- Assign enquiries to individual salespeople.

### 3. Follow-Up Management
- Set follow-up dates.
- Update lead status.
- Add follow-up notes.
- View pending follow-ups.

### 4. Communication History
- Maintain communication records for each enquiry.
- Retrieve the communication history of a lead.

### 5. AI-Assisted Follow-Up
- Generate suggested next actions for enquiries.
- Generate follow-up email content.

### 6. Reports
- View daily follow-up information.
- Access follow-up summary reports.

## Technology Stack

- **Backend:** Python, FastAPI
- **Frontend:** HTML, CSS, JavaScript
- **Database:** PostgreSQL
- **AI Integration:** LLM-based enquiry assistance
- **API Documentation:** Swagger UI

## Project Structure

```text
ai-automation-followup/
│
├── main.py
├── index.html
├── pyproject.toml
├── .python-version
├── .gitignore
└── README.md
```

## Run Locally

### 1. Clone the repository

```bash
git clone YOUR_GITHUB_REPOSITORY_URL
cd ai-automation-followup
```

### 2. Create a virtual environment

```bash
python -m venv venv
```

Activate it on Windows:

```bash
venv\Scripts\activate
```

### 3. Install dependencies

Install the packages specified in `pyproject.toml` using your project's configured package manager.

### 4. Configure environment variables

Create a `.env` file and add the required configuration:

```env
DATABASE_URL=your_database_url
GROQ_API_KEY=your_groq_api_key
RESEND_API_KEY=your_resend_api_key
```

Add any other environment variables required by the application.

### 5. Start the application

```bash
uvicorn main:app --reload
```

Open:

```text
http://127.0.0.1:8000
```

## API Documentation

FastAPI automatically provides interactive API documentation.

```text
http://127.0.0.1:8000/docs
```

## Security

- Environment variables are used for sensitive configuration.
- `.env` and virtual environment files are excluded from Git.
- API credentials should never be committed to the repository.

## Project Purpose

This project aims to simplify sales enquiry handling by combining enquiry organization, team assignment, follow-up tracking, communication history, and AI-assisted actions in one application.
