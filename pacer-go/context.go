import (

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"html/template"
	"log"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"pacer/models"
)

// ContextKey is a typed key for context values.
type contextKey string

const userContextKey contextKey = "user"

// PageData is the generic data struct passed to all templates.
type PageData struct {
	User       *models.User
	CourseUser *models.CourseUser
	Course     *models.Course
	Flash      []FlashMessage
	ActiveTab  string
	Data       map[string]any
}

// FlashMessage is a single-use UI notification.
type FlashMessage struct {
	Type    string // success, error, warning, info
	Message string
}

__E2F__ && tail -5 context.go 
